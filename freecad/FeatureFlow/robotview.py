# SPDX-License-Identifier: LGPL-2.1-or-later
"""The robot's way, points and tool in the 3D view, and parts that its gripper carries.

Nothing of this is stored in the document.
"""
import FreeCADGui as Gui

from . import robot

PTP, LINE, BAD, MARK = (.95, .62, .12), (.18, .52, .95), (.90, .25, .22), (.13, .72, .42)


class RobotView:
    def __init__(self):
        self._root = self._view = None
        self._owner = self._state = None
        self._carried = {}

    def shown(self):
        return self._root is not None

    def update(self, owner, found, chosen=None):
        """found: the plan or None; chosen: number of the step that is marked."""
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if owner is None or not hasattr(view, "getSceneGraph"):
            return self.hide()
        if view != self._view or owner != self._owner:
            self.hide()
            self._build(view, owner)
        place = owner.getGlobalPlacement()
        self._foot.translation.setValue(*place.Base)
        self._foot.rotation.setValue(*place.Rotation.Q)
        state = (id(found), chosen, getattr(owner, robot.DATA), tuple(getattr(owner, robot.PROGRAM)))
        if state != self._state:
            self._state = state
            self._draw_way(found, chosen)
        self.move()

    def move(self):
        """The tool's axes follow the robot."""
        if self.shown():
            at = robot.tip(self._owner)
            self._tool.translation.setValue(*at.Base)
            self._tool.rotation.setValue(*at.Rotation.Q)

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
        view.getSceneGraph().addChild(root)

    def _draw_way(self, found, chosen):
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
            self._show(obj, obj.Placement)
            del self._carried[obj]
        for obj, move in moved.items():
            if self._carried.get(obj) != move:
                self._carried[obj] = move
                # From the document's place to the one inside the object's own group.
                outer = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
                self._show(obj, outer.inverse().multiply(move).multiply(outer).multiply(
                    obj.Placement))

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
            self.carry({})
        except Exception:  # the document is closed
            self._carried = {}
        root, self._root = self._root, None
        if root is None:
            return
        try:
            self._view.getSceneGraph().removeChild(root)
        except Exception:  # the view is closed
            pass
        root.unref()
        self._view = self._owner = self._state = None
