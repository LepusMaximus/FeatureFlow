# SPDX-License-Identifier: LGPL-2.1-or-later
"""The robot's way, points and tool in the 3D view, and parts that its gripper carries.

Nothing of this is stored in the document.
"""
import FreeCADGui as Gui

from . import robot, robotcamera

CONE = (.62, .45, .95)
PTP, LINE, BAD, MARK = (.95, .62, .12), (.18, .52, .95), (.90, .25, .22), (.13, .72, .42)


class RobotView:
    def __init__(self):
        self._root = self._view = None
        self._owner = self._state = None
        self._carried, self._switched = {}, set()

    def shown(self):
        return self._root is not None

    def update(self, owner, found, chosen=None, hit=None):
        """found: the plan or None; chosen: number of the step that is marked.

        hit: for each moment of the plan whether the robot hits something, if known.
        """
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if owner is None or not hasattr(view, "getSceneGraph"):
            return self.hide()
        if view != self._view or owner != self._owner:
            self.hide()
            self._build(view, owner)
        place = owner.getGlobalPlacement()
        self._foot.translation.setValue(*place.Base)
        self._foot.rotation.setValue(*place.Rotation.Q)
        state = (id(found), id(hit), chosen, getattr(owner, robot.DATA), tuple(getattr(owner, robot.PROGRAM)))
        if state != self._state:
            self._state = state
            self._draw_way(found, chosen, hit)
        self._draw_camera(robotcamera.data(owner))
        self.move()

    def move(self):
        """The tool's axes follow the robot."""
        if self.shown():
            at = robot.tip(self._owner)
            self._tool.translation.setValue(*at.Base)
            self._tool.rotation.setValue(*at.Rotation.Q)
            if self._eye.whichChild.getValue() >= 0:
                at = self._owner.getGlobalPlacement().inverse().multiply(
                    robotcamera.pose(self._owner))
                self._sight.translation.setValue(*at.Base)
                self._sight.rotation.setValue(*at.Rotation.Q)

    def _draw_camera(self, found):
        """The housing, and the lines that go through the corners of the picture."""
        from pivy import coin

        self._eye.whichChild = 0 if found else -1
        if not found or found == self._seen:
            return
        self._seen = found
        wide, high, _per_pixel = robotcamera.field(found)
        a, b, z = wide / 2, high / 2, found["distance"]
        corners = [(-a, -b, z), (a, -b, z), (a, b, z), (-a, b, z)]
        lines = [[(0, 0, 0), p] for p in corners] + [corners + corners[:1],
                                                     [(0, -b, z), (0, -b * .85, z)]]
        size = max(16., robot.chain(self._owner).reach * .022)
        self._cone.removeAllChildren()
        tone, width = coin.SoBaseColor(), coin.SoDrawStyle()
        tone.rgb.setValue(*CONE)
        width.lineWidth = 2
        places, drawn = coin.SoCoordinate3(), coin.SoLineSet()
        points = [tuple(map(float, p)) for line in lines for p in line]
        places.point.setValues(0, len(points), points)
        drawn.numVertices.setValues(0, len(lines), [len(line) for line in lines])
        for node in (tone, width, places, drawn):
            self._cone.addChild(node)
        light, dark, back, box = (coin.SoLightModel(), coin.SoMaterial(), coin.SoTranslation(),
                                  coin.SoCube())
        light.model = coin.SoLightModel.PHONG
        dark.diffuseColor.setValue(.25, .27, .32)
        back.translation.setValue(0, 0, -size * .9)
        box.width, box.height, box.depth = size * 1.6, size * 1.2, size * 1.8
        for node in (light, dark, back, box):
            self._cone.addChild(node)

    def _build(self, view, owner):
        from pivy import coin

        self._view, self._owner, self._state = view, owner, None
        self._root = root = coin.SoSeparator()
        root.ref()
        root.setName("FeatureFlow_Robot")
        style = coin.SoPickStyle()
        style.style = coin.SoPickStyle.UNPICKABLE
        root.addChild(style)
        self._foot = coin.SoTransform()
        root.addChild(self._foot)
        light = coin.SoLightModel()
        light.model = coin.SoLightModel.BASE_COLOR
        root.addChild(light)
        self._way = coin.SoSeparator()
        root.addChild(self._way)
        self._hits, self._struck = coin.SoSeparator(), []
        above = coin.SoAnnotation()
        self._tool = coin.SoTransform()
        above.addChild(self._tool)
        width = coin.SoDrawStyle()
        width.lineWidth = 3
        above.addChild(width)
        size = max(40., robot.chain(owner).reach * .09)
        for color, end in (((.90, .22, .20), (size, 0, 0)), ((.20, .70, .30), (0, size, 0)),
                           ((.20, .45, .95), (0, 0, size))):
            tone, ends, line = coin.SoBaseColor(), coin.SoCoordinate3(), coin.SoLineSet()
            tone.rgb.setValue(*color)
            ends.point.setValues(0, 2, [(0, 0, 0), end])
            for node in (tone, ends, line):
                above.addChild(node)
        root.addChild(above)
        root.addChild(self._hits)
        self._eye = coin.SoSwitch()
        self._sight, self._cone, self._seen = coin.SoTransform(), coin.SoSeparator(), None
        self._eye.addChild(coin.SoSeparator())
        self._eye.getChild(0).addChild(self._sight)
        self._eye.getChild(0).addChild(self._cone)
        root.addChild(self._eye)
        view.getSceneGraph().addChild(root)

    def _draw_way(self, found, chosen, hit):
        from pivy import coin

        way = self._way
        way.removeAllChildren()
        if found is None:
            return
        steps = robot.steps(self._owner)
        width = coin.SoDrawStyle()
        width.lineWidth = 2
        way.addChild(width)
        tips = found["tips"][:, :3, 3]
        for number in range(found["done"]):
            if steps[number]["kind"] not in robot.MOVES:
                continue
            own = [i for i, s in enumerate(found["step"]) if s == number]
            if not own:
                continue
            line = [tuple(map(float, tips[i])) for i in range(
                max(own[0] - 1, 0), own[-1] + 1)]
            tone, places, drawn = coin.SoBaseColor(), coin.SoCoordinate3(), coin.SoLineSet()
            tone.rgb.setValue(*(PTP if steps[number]["kind"] == "ptp" else LINE))
            places.point.setValues(0, len(line), line)
            for node in (tone, places, drawn):
                way.addChild(node)
        if hit is not None and hit.any():
            front = coin.SoAnnotation()  # also where the way is inside a part
            way.addChild(front)
            wide = coin.SoDrawStyle()
            wide.lineWidth = 5
            tone = coin.SoBaseColor()
            tone.rgb.setValue(*BAD)
            front.addChild(wide)
            front.addChild(tone)
            edges = [i for i in range(len(hit) + 1)
                     if (i < len(hit) and hit[i]) != (i > 0 and hit[i - 1])]
            for begin, end in zip(edges[::2], edges[1::2]):
                line = [tuple(map(float, p)) for p in tips[max(begin - 1, 0):end + 1]]
                places, drawn = coin.SoCoordinate3(), coin.SoLineSet()
                places.point.setValues(0, len(line), line)
                front.addChild(places)
                front.addChild(drawn)
        bad = {p[0] for p in found["problems"] if p[1] != "slow"}
        above, labels = coin.SoAnnotation(), {}
        for number, step in enumerate(steps):
            if step["kind"] not in robot.MOVES or len(step["joints"]) != len(
                    robot.data(self._owner)["axes"]):
                continue
            spot = coin.SoSeparator()
            place, tone = coin.SoTranslation(), coin.SoBaseColor()
            at = robot.tip(self._owner, step["joints"]).Base
            place.translation.setValue(*at)
            tone.rgb.setValue(*(BAD if number in bad else MARK if number == chosen else
                                PTP if step["kind"] == "ptp" else LINE))
            dot = coin.SoMarkerSet()
            origin = coin.SoCoordinate3()
            origin.point.setValue(0, 0, 0)
            dot.markerIndex = (coin.SoMarkerSet.CIRCLE_FILLED_9_9 if number == chosen
                               else coin.SoMarkerSet.CIRCLE_FILLED_7_7)
            for node in (place, tone, origin, dot):
                spot.addChild(node)
            spots = tuple(round(x, 1) for x in at)
            if spots in labels:  # several points at the same place share a line
                text, names = labels[spots]
                names.append(step["name"])
            else:
                font, text, names = coin.SoFont(), coin.SoText2(), [step["name"]]
                font.name, font.size = "sans", 14
                spot.addChild(font)
                spot.addChild(text)
                labels[spots] = text, names
            text.string = "  " + ", ".join(names)
            above.addChild(spot)
        way.addChild(above)

    # --- parts that hit each other ------------------------------------------------------
    def strike(self, struck):
        """struck: [(body, its pose in the document)], shown red over the parts themselves."""
        from pivy import coin

        if not self.shown():
            return
        if [b for b, _p in struck] != [b for b, _p, _n in self._struck]:
            self._hits.removeAllChildren()
            self._struck = []
            if struck:
                own = coin.SoTransform()  # back from the robot's foot to the document
                place = self._owner.getGlobalPlacement().inverse()
                own.translation.setValue(*place.Base)
                own.rotation.setValue(*place.Rotation.Q)
                light, look = coin.SoLightModel(), coin.SoMaterial()
                light.model = coin.SoLightModel.PHONG
                look.diffuseColor.setValue(*BAD)
                look.emissiveColor.setValue(.35, .05, .04)
                look.transparency = .25
                front = coin.SoPolygonOffset()
                front.factor, front.units = -2., -2.
                for node in (own, light, look, front):
                    self._hits.addChild(node)
            for body, _pose in struck:
                one, move = coin.SoSeparator(), coin.SoMatrixTransform()
                hints = coin.SoShapeHints()
                hints.creaseAngle = .5
                hints.vertexOrdering = coin.SoShapeHints.COUNTERCLOCKWISE
                places, faces = coin.SoCoordinate3(), coin.SoIndexedFaceSet()
                places.point.setValues(0, len(body.points), body.points.tolist())
                corners = [k for t in body.triangles.tolist() for k in (*t, -1)]
                faces.coordIndex.setValues(0, len(corners), corners)
                for node in (move, hints, places, faces):
                    one.addChild(node)
                self._hits.addChild(one)
                self._struck.append((body, None, move))
        for (_body, _old, move), (_same, pose) in zip(self._struck, struck):
            # Coin's matrices are the other way round.
            move.matrix.setValue(coin.SbMatrix(*(float(x) for x in pose.T.ravel())))

    # --- parts in the gripper ---------------------------------------------------------
    @staticmethod
    def _transform(obj):
        """The node that puts the object in its place in the view."""
        from pivy import coin

        search = coin.SoSearchAction()
        search.setType(coin.SoTransform.getClassTypeId())
        search.setInterest(coin.SoSearchAction.FIRST)
        search.setSearchingAll(True)
        search.apply(obj.ViewObject.RootNode)
        path = search.getPath()
        return path.getTail() if path else None

    def carry(self, moved):
        """moved: {object: Placement} it has moved from its place in the model."""
        for obj in [o for o in self._carried if o not in moved]:
            del self._carried[obj]
            try:
                place = obj.Placement
            except ReferenceError:  # deleted, or its document is closed
                continue
            self._show(obj, place)
        for obj, move in moved.items():
            if self._carried.get(obj) != move:
                self._carried[obj] = move
                # From the document's place to the one inside the object's own group.
                outer = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
                self._show(obj, outer.inverse().multiply(move).multiply(outer).multiply(
                    obj.Placement))

    def stage(self, moved, hidden):
        """Like carry, for many parts that come and go. Parts in neither look as in the model."""
        self.carry(moved)
        for obj in {*self._switched, *moved, *hidden}:
            try:
                visible = obj.ViewObject.Visibility if obj not in moved and obj not in hidden else (
                    obj in moved)
                node, mode = obj.ViewObject.SwitchNode, max(obj.ViewObject.DefaultMode, 0)
            except Exception:  # deleted meanwhile
                continue
            if node.whichChild.getValue() != (mode if visible else -1):
                node.whichChild = mode if visible else -1
        self._switched = {*moved, *hidden}

    def _show(self, obj, place):
        try:
            node = self._transform(obj)
        except Exception:  # deleted meanwhile
            return
        if node is not None:
            node.translation.setValue(*place.Base)
            node.rotation.setValue(*place.Rotation.Q)

    def hide(self):
        try:
            self.stage({}, [])
        except Exception:  # the document is closed
            self._carried, self._switched = {}, set()
        root, self._root = self._root, None
        if root is None:
            return
        try:
            self._view.getSceneGraph().removeChild(root)
        except Exception:  # the view is closed
            pass
        root.unref()
        self._view = self._owner = self._state = None
