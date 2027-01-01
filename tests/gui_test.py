# SPDX-License-Identifier: LGPL-2.1-or-later
"""Drives FeatureFlow in a real FreeCAD window. Start it with tests/run.sh."""
import io
import math
import os
import zipfile
import re
import sys
import traceback

import FreeCAD as App
import FreeCADGui as Gui
import Part
import Sketcher
from PySide import QtCore, QtGui, QtWidgets
from PySide6 import QtTest  # no FreeCAD wrapper for this one

Qt = QtCore.Qt
OUT = os.environ["FEATUREFLOW_TEST_OUT"]
LOG = open(os.path.join(OUT, "result.txt"), "w")
failed = []
V = App.Vector
HIDDEN = QtWidgets.QApplication.platformName() == "offscreen"


def check(name, ok, info=""):
    print(("ok   " if ok else "FAIL ") + name, info, file=LOG, flush=True)
    if not ok:
        failed.append(name)


def shot(name):
    Gui.getMainWindow().grab().save(os.path.join(OUT, name + ".png"))


def rectangle(sketch, x, y, w, h):
    p = [V(x, y), V(x + w, y), V(x + w, y + h), V(x, y + h)]
    first = sketch.GeometryCount
    for i in range(4):
        sketch.addGeometry(Part.LineSegment(p[i], p[(i + 1) % 4]))
    for i in range(4):
        sketch.addConstraint(
            Sketcher.Constraint("Coincident", first + i, 2, first + (i + 1) % 4, 1))


def key(code, mods=Qt.NoModifier):
    widget = QtWidgets.QApplication.focusWidget()
    QtTest.QTest.keyClick(widget, code, mods)


def popup():
    return QtWidgets.QApplication.activePopupWidget()


def steps():
    from freecad.FeatureFlow import catalog, controller, settings, workflow

    mw = Gui.getMainWindow()
    mw.resize(1500, 900)
    prefs = App.ParamGet("User parameter:BaseApp/Preferences/View")
    style_before = prefs.GetString("NavigationStyle")
    Gui.activateWorkbench("PartDesignWorkbench")
    yield 300
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    check("ribbon visible", c.ribbon and c.ribbon.isVisible())
    missing = []
    for _k, _t, groups in catalog.TABS:
        for group in groups:
            for item in group:
                for name in [item[0]] + [i[0] for i in (item[2] if len(item) > 2 else [])]:
                    if catalog.command(name) is None:
                        missing.append(name)
    for bar in catalog.SHORTCUT_BAR.values():
        missing += [i[0] for i in bar if catalog.command(i[0]) is None]
    check("all commands exist", not missing, sorted(set(missing)))
    for tab in ("sketch", "surfaces", "evaluate", "assembly", "drawing", "simulation", "features"):
        c.ribbon.show_tab(tab)
        yield 150
        shot("tab_" + tab)
        noicon = [b.command for b in c.ribbon.stack.currentWidget().findChildren(QtWidgets.QToolButton)
                  if hasattr(b, "command") and b.icon().isNull()]
        check("icons " + tab, not noicon, noicon)

    # plane selected + Sketch, with no document at all
    Gui.runCommand("FeatureFlow_Sketch")
    yield 800
    doc = App.ActiveDocument
    check("document and body created", doc and doc.getObject("Body") is not None)
    check("asks for a plane", Gui.Control.activeDialog())
    # The same question for a boss, then cancelled: nothing may stay pending.
    workflow._pending = "PartDesign_Pad"
    cancel = [b.button(QtWidgets.QDialogButtonBox.Cancel)
              for b in mw.findChildren(QtWidgets.QDialogButtonBox)
              if b.isVisible() and b.button(QtWidgets.QDialogButtonBox.Cancel)]
    check("has cancel", cancel)
    if cancel:
        cancel[0].click()
    mw.activateWindow()
    QtWidgets.QApplication.setActiveWindow(mw)  # macOS may keep another app in front
    yield 1200
    check("cancel clears pending", workflow._pending is None, mw.isActiveWindow())
    check("cancel leaves no sketch", not [o for o in doc.Objects if workflow.is_sketch(o)])
    body = workflow.ensure_body()
    yield 200
    plane = [o for o in body.Origin.OriginFeatures if o.Name.startswith("XY")][0]

    # boss with only a plane selected: sketch first, then the feature by itself
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(plane)
    Gui.runCommand("FeatureFlow_ExtrudeBoss")
    yield 1200
    sketch = workflow.edited_sketch()
    check("boss starts a sketch", sketch is not None)
    check("sketch tab", c.ribbon.current() == "sketch")
    check("ribbon stays in sketch", c.ribbon.isVisible(), Gui.activeWorkbench().name())
    rectangle(sketch, 0, 0, 40, 30)
    doc.recompute()
    yield 500
    shot("in_sketch")
    Gui.runCommand("FeatureFlow_Sketch")
    yield 1500
    pads = [o for o in doc.Objects if o.TypeId == "PartDesign::Pad"]
    check("boss follows the sketch", len(pads) == 1)
    check("features tab", c.ribbon.current() == "features")
    check("ribbon stays in feature dialog", c.running and c.ribbon.isVisible())
    shot("boss_dialog")
    ok = [b.button(QtWidgets.QDialogButtonBox.Ok)
          for b in mw.findChildren(QtWidgets.QDialogButtonBox)
          if b.isVisible() and b.button(QtWidgets.QDialogButtonBox.Ok)]
    ok[0].click()
    yield 900
    check("back in FeatureFlow", Gui.activeWorkbench().name() == "FeatureFlowWorkbench",
          Gui.activeWorkbench().name())
    check("solid", body.Shape.Volume > 1000, body.Shape.Volume)
    before = body.Shape.Volume

    # cut from inside a sketch on the top face
    top = max(range(len(pads[0].Shape.Faces)),
              key=lambda i: pads[0].Shape.Faces[i].CenterOfMass.z) + 1
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(pads[0], f"Face{top}")
    Gui.runCommand("FeatureFlow_Sketch")
    yield 1200
    sketch = workflow.edited_sketch()
    check("sketch on face", sketch is not None and sketch.AttachmentSupport)
    if sketch:
        rectangle(sketch, 5, 5, 10, 10)
        doc.recompute()
        Gui.runCommand("FeatureFlow_ExtrudeCut")
        yield 1500
        cuts = [o for o in doc.Objects if o.TypeId == "PartDesign::Pocket"]
        check("cut closes sketch and starts", len(cuts) == 1)
        Gui.ActiveDocument.resetEdit()
        Gui.Control.closeDialog()
        doc.recompute()
        yield 400
        check("cut removes material", body.Shape.Volume < before, body.Shape.Volume)

    # keys
    mw.activateWindow()
    QtWidgets.QApplication.setActiveWindow(mw)
    view = Gui.ActiveDocument.ActiveView
    view.graphicsView().setFocus()
    yield 400
    check("test window is in front (click it if not)", mw.isActiveWindow())
    check("3D view has focus", c.keys._widget is not None,
          str(QtWidgets.QApplication.focusWidget()))
    if QtWidgets.QApplication.focusWidget():
        Gui.runCommand("Std_ViewIsometric")
        yield 900
        key(Qt.Key_5, Qt.ControlModifier)
        yield 1200
        d = view.getViewDirection()
        check("Ctrl+5 is top", d.z < -0.99, d)
        key(Qt.Key_S)
        yield 400
        check("S opens bar", popup() is not None)
        if popup():
            popup().grab().save(os.path.join(OUT, "s_bar.png"))
            popup().close()
        yield 200
        visible = body.ViewObject.Visibility
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(body)
        key(Qt.Key_Space)
        yield 400
        check("Space opens views", popup() is not None)
        if popup():
            popup().grab().save(os.path.join(OUT, "views.png"))
            popup().close()
        check("Space keeps visibility", body.ViewObject.Visibility == visible)
        yield 200
        key(Qt.Key_G)
        key(Qt.Key_S)
        yield 400
        check("G, S stays FreeCAD's", popup() is None)
        if popup():
            popup().close()

    # mouse, per view and reversible
    original = view.getNavigationType()
    settings.put("Mouse", True)
    c._apply_mouse()
    check("mouse on", view.getNavigationType() == controller.MOUSE_STYLE)
    shot("final")
    c.show_options  # opened by hand; modal

    # leaving restores everything
    Gui.activateWorkbench("PartWorkbench")
    yield 600
    check("ribbon hidden outside", not c.ribbon.isVisible())
    check("mouse restored", view.getNavigationType() == original)
    check("keys released", c.keys._widget is None)
    check("preference untouched", prefs.GetString("NavigationStyle") == style_before)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 500
    check("ribbon returns", c.ribbon.isVisible())
    settings.put("Mouse", False)
    settings.put("Labels", False)
    c.apply_settings()
    yield 300
    check("settings rebuild", c.ribbon.isVisible())
    settings.put("Labels", True)
    c.apply_settings()
    yield 200


def relation_steps():
    from freecad.FeatureFlow import controller, relations as R, workflow

    mw = Gui.getMainWindow()
    mw.resize(1500, 900)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 500
    c = controller.instance()
    bar = c.relation_bar
    doc = App.newDocument()
    sk = doc.addObject("Sketcher::SketchObject", "Sketch")
    doc.recompute()
    Gui.ActiveDocument.setEdit(sk)
    yield 900

    def line(x1, y1, x2, y2, construction=False):
        return sk.addGeometry(Part.LineSegment(V(x1, y1), V(x2, y2)), construction)

    def circle(x, y, r):
        return sk.addGeometry(Part.Circle(V(x, y), V(0, 0, 1), r))

    def E(geo, pos=0):
        return R.Entity(geo, pos, "point" if pos else R._kind(sk, geo))

    def clean():
        sk.deleteAllGeometry()
        sk.solve()

    G = lambda i: sk.Geometry[i]
    near = lambda a, b: abs(a - b) < 1e-5

    def case(name, key, entities, holds, expect=1):
        fits = key in R.applicable(sk, entities)
        error = R.apply(sk, key, entities)
        try:
            good = holds()
        except Exception as err:
            good, error = False, error or str(err)
        check("relation " + name, fits and not error and good and sk.solve() == 0,
              (fits, error, [x.Type for x in sk.Constraints]))
        found = [k for _i, k in R.existing(sk, entities)]
        check("  listed as", len(found) == expect, found)
        clean()

    par = lambda a, b: (G(a).EndPoint - G(a).StartPoint).cross(
        G(b).EndPoint - G(b).StartPoint).Length < 1e-4
    a = line(0, 0, 10, 1)
    case("horizontal", "horizontal", [E(a)], lambda: near(G(0).StartPoint.y, G(0).EndPoint.y))
    a, b = line(0, 0, 10, 1), line(0, 5, 10, 7)
    case("points vertical", "vertical", [E(a, 1), E(b, 2)],
         lambda: near(G(0).StartPoint.x, G(1).EndPoint.x))
    a, b = line(0, 0, 10, 1), line(15, 5, 25, 7)
    case("collinear", "collinear", [E(a), E(b)], lambda: par(0, 1) and
         (G(1).StartPoint - G(0).StartPoint).cross(G(0).EndPoint - G(0).StartPoint).Length < 1e-4)
    a, b, d = line(0, 0, 10, 1), line(0, 5, 10, 7), line(0, 9, 10, 8)
    case("parallel, three lines", "parallel", [E(a), E(b), E(d)],
         lambda: par(0, 1) and par(0, 2), 2)
    a, b = line(0, 0, 10, 1), line(0, 5, 1, 15)
    case("perpendicular", "perpendicular", [E(a), E(b)], lambda: abs(
        (G(0).EndPoint - G(0).StartPoint).dot(G(1).EndPoint - G(1).StartPoint)) < 1e-4)
    a, b = line(0, 0, 10, 1), circle(5, 8, 4)
    case("tangent", "tangent", [E(a), E(b)], lambda: near(
        G(1).Center.distanceToLine(G(0).StartPoint, G(0).EndPoint - G(0).StartPoint), G(1).Radius))
    a, b = circle(0, 0, 3), circle(1, 8, 4)
    case("concentric", "concentric", [E(a), E(b)],
         lambda: (G(0).Center - G(1).Center).Length < 1e-5 and not near(G(0).Radius, G(1).Radius))
    a, b = circle(0, 0, 3), circle(1, 8, 4)
    case("coradial", "coradial", [E(a), E(b)], lambda: (
        G(0).Center - G(1).Center).Length < 1e-5 and near(G(0).Radius, G(1).Radius), 2)
    a, b = line(0, 0, 10, 0), line(4, 5, 9, 9)
    case("midpoint", "midpoint", [E(a), E(b, 1)], lambda: (
        (G(0).StartPoint + G(0).EndPoint) * 0.5 - G(1).StartPoint).Length < 1e-5)
    a, b = line(0, 0, 10, 0), line(4, 5, 9, 9)
    case("coincident on line", "coincident", [E(a), E(b, 1)], lambda: G(1).StartPoint
         .distanceToLine(G(0).StartPoint, G(0).EndPoint - G(0).StartPoint) < 1e-5)
    a, b = line(0, 0, 10, 0), line(4, 5, 9, 9)
    case("equal", "equal", [E(a), E(b)], lambda: near(G(0).length(), G(1).length()))
    m, a, b = line(0, -9, 0, 9, True), line(3, 0, 8, 4), line(-9, 5, -3, 1)
    case("symmetric lines", "symmetric", [E(m), E(a), E(b)], lambda: par(0, 0), 2)
    m, a, b = line(0, -9, 0, 9, True), circle(5, 0, 2), circle(-6, 1, 3)
    case("symmetric circles", "symmetric", [E(m), E(a), E(b)],
         lambda: near(G(1).Radius, G(2).Radius), 2)
    a = line(0, 0, 10, 1)
    case("collinear with axis", "collinear", [E(a), E(-1)],
         lambda: near(G(0).StartPoint.y, 0) and near(G(0).EndPoint.y, 0))
    a = line(0, 0, 10, 1)
    case("fix", "fix", [E(a)], lambda: True)
    # tangent at a shared end point
    a = line(-10, 0, 0, 0)
    b = sk.addGeometry(Part.ArcOfCircle(Part.Circle(V(1, 5), V(0, 0, 1), 5), -1.7, 1.0))
    sk.addConstraint(Sketcher.Constraint("Coincident", a, 2, b, 1))
    case("tangent at end", "tangent", [E(a), E(b)],
         lambda: (G(0).EndPoint - G(1).StartPoint).Length < 1e-5)

    # only fitting relations are offered
    a, b = line(0, 0, 10, 1), circle(5, 8, 4)
    check("line and circle offer", R.applicable(sk, [E(a), E(b)]) == ["tangent", "fix"],
          R.applicable(sk, [E(a), E(b)]))
    check("axis alone offers nothing", R.applicable(sk, [E(-1)]) == [])
    # over-defining is refused without a trace
    R.apply(sk, "horizontal", [E(a)])
    count = len(sk.Constraints)
    error = R.apply(sk, "vertical", [E(a)])
    check("over-defined refused", error and len(sk.Constraints) == count and sk.solve() == 0,
          error)
    clean()

    # the bar, through FreeCAD's real selection
    a, b = line(0, 0, 40, 4), line(0, 20, 40, 28)
    doc.recompute()
    yield 300
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, "Sketch", "Edge1")
    yield 400
    check("bar appears", bar.isVisible() and "horizontal" in bar.add_buttons,
          list(bar.add_buttons))
    Gui.Selection.addSelection(doc.Name, "Sketch", "Edge2")
    yield 400
    check("bar follows selection", "parallel" in bar.add_buttons, list(bar.add_buttons))
    menu = Gui.Command.get("FeatureFlow_Rel_parallel")
    check("menu entries follow", menu.isActive()
          and not Gui.Command.get("FeatureFlow_Rel_tangent").isActive())
    if "parallel" in bar.add_buttons:
        bar.add_buttons["parallel"].click()
        yield 500
        check("click adds", [x.Type for x in sk.Constraints] == ["Parallel"] and par(0, 1))
        check("listed with delete", len(bar.delete_buttons) == 1)
        shown = list(bar.add_buttons.values()) + bar.delete_buttons
        check("bar shows its buttons", all(
            b.isVisible() and b.width() >= b.sizeHint().width()
            and bar.rect().contains(b.mapTo(bar, b.rect().bottomRight())) for b in shown),
            (bar.width(), bar.height()))
        bar.grab().save(os.path.join(OUT, "relation_bar.png"))
        shot("relations")
        if bar.isVisible() and "perpendicular" in bar.add_buttons:
            bar.add_buttons["perpendicular"].click()
            yield 500
            check("bar explains refusal", bar.message and len(sk.Constraints) == 1, bar.message)
        if bar.delete_buttons:
            bar.delete_buttons[0].click()
            yield 500
            check("click deletes", len(sk.Constraints) == 0)
        doc.undo()
        yield 200
        check("undo restores", len(sk.Constraints) == 1, [x.Type for x in sk.Constraints])
    Gui.Selection.clearSelection()
    yield 400
    check("bar goes with selection", not bar.isVisible())
    Gui.runCommand("Sketcher_Dimension")
    yield 300
    check("detects running tool", bar.tool_running())
    Gui.Selection.addSelection(doc.Name, "Sketch", "Edge1")
    yield 400
    check("stays away from tools", not bar.isVisible())
    if bar.tool_running():
        Gui.runCommand("Sketcher_StopOperation")
    yield 300
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, "Sketch", "Edge1")
    yield 400
    check("bar returns after tool", bar.isVisible())
    workflow.leave_sketch()
    yield 700
    check("bar closes with sketch", not bar.isVisible())


def mate_steps():
    from freecad.FeatureFlow import controller, mates as M

    Gui.getMainWindow().resize(1500, 900)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 500
    c = controller.instance()
    bar = c.relation_bar
    state = {}

    def build(kind="Part::Box"):
        """Two parts in a fresh assembly; the second lies askew."""
        doc = App.newDocument()
        asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
        asm.newObject("Assembly::JointGroup", "Joints")
        a = asm.newObject(kind, "A")
        b = asm.newObject(kind, "B")
        b.Placement = App.Placement(V(30, 7, 12), App.Rotation(V(1, 2, 3), 25))
        doc.recompute()
        Gui.ActiveDocument.setEdit(asm)
        state.update(doc=doc, asm=asm, a=a, b=b)

    def pick(*names):
        doc, asm = state["doc"], state["asm"]
        Gui.Selection.clearSelection()
        for name in names:
            Gui.Selection.addSelection(doc.Name, asm.Name, name)
        return M.selected(asm) or []

    def face(name, element):  # shapes inside the assembly are already placed
        return state[name].Shape.getElement(element)

    def normal(name, element):
        return face(name, element).normalAt(0, 0)

    def gap(e1, e2):
        return abs((face("b", e2).CenterOfMass - face("a", e1).CenterOfMass).dot(normal("a", e1)))

    def run(title, key, names, holds, value=None):
        ents = pick(*names)
        fits = key in M.applicable(state["asm"], ents)
        message = M.apply(state["asm"], key, ents, value)
        joints = [j for j in M._joint_list(state["asm"]) if hasattr(j, "JointType")]
        try:
            good = holds()
        except Exception as err:
            good = repr(err)
        check("mate " + title, fits and joints and good is True,
              (fits, message, good, [j.JointType for j in joints]))
        listed = [k for _i, k in M.existing(state["asm"], ents)]
        check("  listed as " + key, key in listed, listed)
        check("  first part fixed", state["a"].Placement.isSame(App.Placement(), 1e-6))

    flat = lambda x, y: abs(abs(normal("a", x).dot(normal("b", y))) - 1) < 1e-5
    build()
    yield 900
    check("assembly tab", c.ribbon.current() == "assembly", c.ribbon.current())
    run("coincident", "coincident", ["A.Face6", "B.Face5"],
                 lambda: flat("Face6", "Face5") and gap("Face6", "Face5") < 1e-4)
    # coincident must leave sliding free, so a second one can be added
    run("second coincident", "coincident", ["A.Face1", "B.Face1"],
        lambda: gap("Face1", "Face1") < 1e-4 and gap("Face6", "Face5") < 1e-4)
    run("third coincident", "coincident", ["A.Face3", "B.Face3"],
        lambda: gap("Face3", "Face3") < 1e-4 and gap("Face1", "Face1") < 1e-4)
    count = len(M._joint_list(state["asm"]))
    placed = state["b"].Placement.copy()
    message = M.apply(state["asm"], "distance", pick("A.Face6", "B.Face5"), 5.0)
    check("conflict refused", message and len(M._joint_list(state["asm"])) == count
          and state["b"].Placement.isSame(placed, 1e-5), message)
    build()
    yield 600
    run("distance", "distance", ["A.Face6", "B.Face5"],
        lambda: flat("Face6", "Face5") and abs(gap("Face6", "Face5") - 7) < 1e-4, 7.0)
    build()
    state["b"].Placement = App.Placement(V(3, 2, -40), App.Rotation(V(1, 2, 3), 25))
    yield 600
    run("distance on the other side", "distance", ["A.Face5", "B.Face6"],
        lambda: abs(gap("Face5", "Face6") - 7) < 1e-4, 7.0)
    build()
    yield 600
    run("point on face", "coincident", ["A.Face6", "B.Vertex1"], lambda: abs(
        state["b"].Shape.Vertex1.Point.z - 10) < 1e-4)
    build()
    yield 600
    run("edge on edge", "coincident", ["A.Edge1", "B.Edge1"], lambda: max(
        v.Point.distanceToLine(state["a"].Shape.Edge1.Curve.Location,
                               state["a"].Shape.Edge1.Curve.Direction)
        for v in state["b"].Shape.Edge1.Vertexes) < 1e-4)
    build()
    yield 600
    run("edge parallel to face", "parallel", ["A.Face6", "B.Edge1"], lambda: abs(
        state["b"].Shape.Edge1.tangentAt(0).z) < 1e-5)
    build()
    yield 600
    run("parallel", "parallel", ["A.Face6", "B.Face5"], lambda: flat("Face6", "Face5"))
    build()
    yield 600
    run("perpendicular", "perpendicular", ["A.Face6", "B.Face5"],
        lambda: abs(normal("a", "Face6").dot(normal("b", "Face5"))) < 1e-4)
    build()
    yield 600
    run("angle", "angle", ["A.Face6", "B.Face5"], lambda: abs(
        abs(normal("a", "Face6").dot(normal("b", "Face5"))) - 0.5) < 1e-4, 60.0)
    build()
    yield 600
    old = state["b"].Placement.copy()
    run("lock", "lock", ["A.Face6", "B.Face5"],
        lambda: state["b"].Placement.isSame(old, 1e-5))
    build("Part::Cylinder")
    yield 600

    def coaxial():
        s1, s2 = face("a", "Face1").Surface, face("b", "Face1").Surface
        return (s1.Axis.cross(s2.Axis).Length < 1e-5
                and (s2.Center - s1.Center).cross(s1.Axis).Length < 1e-4)

    height = lambda: face("b", "Face1").CenterOfMass.z
    start = height()
    run("concentric", "concentric", ["A.Face1", "B.Face1"], coaxial)
    check("concentric keeps axial position", abs(height() - start) < 1e-3, (start, height()))
    build("Part::Cylinder")
    yield 600
    run("tangent cylinders", "tangent", ["A.Face1", "B.Face1"], lambda: abs(
        (face("b", "Face1").Surface.Center - face("a", "Face1").Surface.Center).cross(
            face("a", "Face1").Surface.Axis).Length - 4) < 1e-3)
    build("Part::Cylinder")
    yield 600
    run("tangent to plane", "tangent", ["A.Face2", "B.Face1"], lambda: abs(
        face("b", "Face1").Surface.Axis.z) < 1e-5 and abs(
        abs(face("b", "Face1").Surface.Center.z - face("a", "Face2").CenterOfMass.z) - 2) < 1e-4)

    # the everyday case: two links to one PartDesign body
    doc = App.newDocument()
    body = doc.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "Box")
    asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
    asm.newObject("Assembly::JointGroup", "Joints")
    links = [asm.newObject("App::Link", n) for n in ("LinkA", "LinkB")]
    for link in links:
        link.LinkedObject = body
    links[1].Placement = App.Placement(V(30, 7, 12), App.Rotation(V(1, 2, 3), 25))
    doc.recompute()
    Gui.ActiveDocument.setEdit(asm)
    state.update(doc=doc, asm=asm, a=links[0], b=links[1])
    yield 700
    top = [i + 1 for i, f in enumerate(box.Shape.Faces) if f.CenterOfMass.z > 9.99][0]
    low = [i + 1 for i, f in enumerate(box.Shape.Faces) if f.CenterOfMass.z < 0.01][0]

    def link_gap():
        faces = [Part.getShape(asm, f"{n}.Box.Face{i}", needSubElement=True)
                 for n, i in (("LinkA", top), ("LinkB", low))]
        n = faces[0].normalAt(0, 0)
        return (abs((faces[1].CenterOfMass - faces[0].CenterOfMass).dot(n)) < 1e-4
                and abs(abs(faces[1].normalAt(0, 0).dot(n)) - 1) < 1e-5)

    run("linked bodies", "coincident", [f"LinkA.Box.Face{top}", f"LinkB.Box.Face{low}"], link_gap)

    # offers, bar, flip, delete, undo through the real selection
    build()
    yield 700
    check("same part offers nothing",
          M.applicable(state["asm"], pick("A.Face6", "A.Face1")) == [])
    pick("A.Face6")
    yield 350
    check("one face stays quiet", not bar.isVisible())
    pick("A.Face6", "B.Face5")
    yield 400
    check("bar offers mates", bar.isVisible() and "coincident" in bar.add_buttons
          and "concentric" not in bar.add_buttons, list(bar.add_buttons))
    if "coincident" in bar.add_buttons:
        bar.add_buttons["coincident"].click()
        yield 700
        check("click mates", gap("Face6", "Face5") < 1e-4, bar.message)
        check("selection survives", bar.isVisible() and len(bar.delete_buttons) == 1)
        shown = list(bar.add_buttons.values()) + bar.delete_buttons
        check("bar shows its buttons", all(
            b.isVisible() and b.width() >= b.sizeHint().width()
            and bar.rect().contains(b.mapTo(bar, b.rect().bottomRight())) for b in shown),
            (bar.width(), bar.height()))
        bar.grab().save(os.path.join(OUT, "mate_bar.png"))
        shot("mates")
        side = normal("a", "Face6").dot(normal("b", "Face5"))
        if bar.flip_buttons:
            bar.flip_buttons[0].click()
            yield 700
            check("flip turns the part",
                  side * normal("a", "Face6").dot(normal("b", "Face5")) < -0.99
                  and gap("Face6", "Face5") < 1e-4, bar.message)
        if bar.delete_buttons:
            bar.delete_buttons[0].click()
            yield 600
            check("click deletes mate", not [
                j for j in M._joint_list(state["asm"]) if hasattr(j, "JointType")])
    Gui.ActiveDocument.resetEdit()
    yield 400
    check("bar closes with assembly", not bar.isVisible())
    Gui.Selection.clearSelection()
    Gui.runCommand("FeatureFlow_Mate")
    yield 500
    check("Mate opens the assembly", M.active_assembly() is state["asm"]
          or M.active_assembly() == state["asm"])


def mate2_steps():
    """Reference planes, width, symmetric and path on linked PartDesign bodies."""
    from freecad.FeatureFlow import mates as M

    Gui.getMainWindow().resize(1500, 900)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 500
    s = {}
    skew = App.Rotation(V(1, 2, 3), 25)

    def build(count=2):
        doc = App.newDocument()
        s.update(doc=doc, links=[])
        bodies = []
        for name, size in (("Wide", 20), ("Slim", 10)):
            body = doc.addObject("PartDesign::Body", name)
            box = body.newObject("PartDesign::AdditiveBox", name + "Box")
            box.Length = size
            bodies.append(body)
        asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
        asm.newObject("Assembly::JointGroup", "Joints")
        for i in range(count):
            link = asm.newObject("App::Link", f"L{i}")
            link.LinkedObject = bodies[min(i, 1)]
            link.Placement = App.Placement(V(35 * i, 7 * i, 12 * i), skew if i else App.Rotation())
            s["links"].append(link)
        doc.recompute()
        Gui.ActiveDocument.setEdit(asm)
        s.update(asm=asm, bodies=bodies)

    def side(link, axis, sign):
        """Selection name of the box side whose normal is sign * axis."""
        box = s["bodies"][min(link, 1)].Group[0]
        for i, f in enumerate(box.Shape.Faces):
            if f.normalAt(0, 0).dot(axis) * sign > 0.9:
                return f"L{link}.{box.Name}.Face{i + 1}"

    def plane(link, role):
        body = s["bodies"][min(link, 1)]
        found = [o for o in body.Origin.OriginFeatures if o.Name.startswith(role)][0]
        return f"L{link}.{body.Origin.Name}.{found.Name}."

    def pick(*names):
        Gui.Selection.clearSelection()
        for name in names:
            Gui.Selection.addSelection(s["doc"].Name, "Assembly", name)
        return M.selected(s["asm"]) or []

    def at(link, x, y, z):
        return s["links"][link].Placement.multVec(V(x, y, z))

    def turn(link, axis):
        return s["links"][link].Placement.Rotation.multVec(axis)

    X, Y, Z = V(1, 0, 0), V(0, 1, 0), V(0, 0, 1)

    def run(title, key, names, holds, value=None):
        ents = pick(*names)
        keys = M.applicable(s["asm"], ents)
        message = M.apply(s["asm"], key, ents, value)
        try:
            good = holds()
        except Exception as err:
            good = repr(err)
        check(title, key in keys and good is True, (keys, message, good,
              [e.kind for e in ents], str(s["links"][1].Placement)))
        listed = [k for _i, k in M.existing(s["asm"], ents)]
        check("  listed once as " + key, listed == [key], listed)

    def mate():
        return [i for i, _k in M.existing(s["asm"], pick("L0.WideBox.Face1", "L1.SlimBox.Face1"))]

    build()
    yield 500
    run("reference planes coincident", "coincident", [plane(0, "XY"), plane(1, "XY")],
        lambda: abs(at(1, 0, 0, 0).z) < 1e-4 and abs(abs(turn(1, Z).z) - 1) < 1e-6)
    build()
    yield 500
    run("reference plane to face", "distance", [plane(0, "XZ"), side(1, Y, 1)],
        lambda: abs(abs(at(1, 5, 10, 5).y) - 6) < 1e-4, 6.0)
    build()
    yield 500
    origin = s["asm"].Origin
    top = [o for o in origin.OriginFeatures if o.Name.startswith("XY")][0]
    s["links"][0].Placement = App.Placement(V(4, 5, 6), skew)
    run("first part to the assembly's plane", "coincident",
        [f"{origin.Name}.{top.Name}.", plane(0, "XY")],
        lambda: abs(at(0, 0, 0, 0).z) < 1e-4 and abs(abs(turn(0, Z).z) - 1) < 1e-6)
    check("assembly plane stays", origin.Placement.isSame(App.Placement(), 1e-9)
          if hasattr(origin, "Placement") else True)

    build()
    yield 500
    faces = [side(0, X, 1), side(0, X, -1), side(1, X, 1), side(1, X, -1)]
    middle = lambda: abs(at(1, s["bodies"][1].Group[0].Length.Value / 2, 5, 5).x
                         - s["bodies"][0].Group[0].Length.Value / 2) < 1e-4
    run("width centers", "width", faces, lambda: middle() and abs(abs(turn(1, X).x) - 1) < 1e-6)
    was = turn(1, X)
    message = M.flip(s["asm"], mate()[0])
    check("width flips", not message and middle() and turn(1, X).dot(was) < -0.99, message)
    s["bodies"][0].Group[0].Length = 26
    s["bodies"][1].Group[0].Length = 7
    s["doc"].recompute()
    changed = M.refresh(s["asm"])
    check("width follows new sizes", changed == 1 and middle(), (changed, at(1, 3.5, 5, 5)))
    check("three faces are no width", "width" not in M.applicable(s["asm"], pick(*faces[:3])))
    M.remove(s["asm"], mate()[0])
    check("width deleted", not mate())

    build(3)
    yield 500
    s["links"][1].Placement = App.Placement(V(30, 3, 2), skew)
    s["links"][2].Placement = App.Placement(V(45, -4, 8), App.Rotation(V(3, 1, 1), 20))
    run("symmetric about a reference plane", "symmetric",
        [plane(0, "YZ"), side(1, X, -1), side(2, X, -1)],
        lambda: abs(at(1, 0, 5, 5).x + at(2, 0, 5, 5).x) < 1e-4 and at(1, 0, 5, 5).x > 1)
    names = [i for i, _k in M.existing(s["asm"], pick("L1.SlimBox.Face1", "L2.SlimBox.Face1"))]
    message = M.edit(s["asm"], names[0], 12.0)
    check("symmetric value moves both", not message and abs(at(1, 0, 5, 5).x - 12) < 1e-4
          and abs(at(2, 0, 5, 5).x + 12) < 1e-4, (message, at(1, 0, 5, 5), at(2, 0, 5, 5)))
    M.remove(s["asm"], names[0])
    check("symmetric deleted as one", not list(M._real_joints(s["asm"])))
    build(3)
    yield 500
    s["links"][2].Placement = App.Placement(V(-45, -4, 8), App.Rotation(V(3, 1, 1), 20))
    corners = lambda: [min(range(8), key=lambda i: s["bodies"][1].Group[0].Shape.Vertexes[i]
                           .Point.Length) + 1] * 2
    run("symmetric points", "symmetric", [plane(0, "YZ")] + [
        f"L{i + 1}.SlimBox.Vertex{n}" for i, n in enumerate(corners())],
        lambda: abs(at(1, 0, 0, 0).x + at(2, 0, 0, 0).x) < 1e-4)

    # path: spline and a chain of straight edges
    build()
    yield 500
    curve = Part.BSplineCurve()
    curve.interpolate([V(0, 0, 0), V(10, 8, 3), V(20, 0, 9), V(35, 5, 0)])
    rail = s["asm"].newObject("Part::Feature", "Rail")
    rail.Shape = curve.toShape()
    s["doc"].recompute()
    vertex = f"L1.SlimBox.Vertex{corners()[0]}"
    edge = rail.Shape.Edge1
    spot = lambda p: edge.valueAt(edge.getParameterByLength(edge.Length * p / 100))
    pick("Rail.Edge1", vertex)
    run("path on a spline", "path", ["Rail.Edge1", vertex],
        lambda: (at(1, 0, 0, 0) - spot(30)).Length < 1e-4, 30.0)
    name = [i for i, _k in M.existing(s["asm"], pick("Rail.Edge1", vertex))][0]
    message = M.edit(s["asm"], name, 80.0)
    check("path moves along", not message and (at(1, 0, 0, 0) - spot(80)).Length < 1e-4,
          (message, at(1, 0, 0, 0), spot(80)))
    near = M._nearest_percent([edge], spot(62.5))
    check("path starts at the nearest point", abs(near - 62.5) < 1e-3, near)
    build()
    yield 500
    rail = s["asm"].newObject("Part::Feature", "Rail")
    rail.Shape = Part.makePolygon([V(0, 0, 0), V(10, 0, 0), V(10, 30, 0), V(10, 30, 20)])
    s["doc"].recompute()
    run("path over several edges", "path", ["Rail.Edge2", "Rail.Edge3", "Rail.Edge1", vertex],
        lambda: min((at(1, 0, 0, 0) - V(10, 20, 0)).Length,
                    (at(1, 0, 0, 0) - V(10, 30, 0)).Length) < 1e-4, 50.0)
    check("separate edges are no path", "path" not in M.applicable(
        s["asm"], pick("Rail.Edge1", "Rail.Edge3", vertex)))


def dimension_steps():
    """Smart Dimension with mouse events sent to the 3D view."""
    import Part
    from PySide import QtGui
    from freecad.FeatureFlow import controller, dimension as K, workflow

    app, Qt, E = QtWidgets.QApplication, QtCore.Qt, QtCore.QEvent
    mw = Gui.getMainWindow()
    mw.resize(1500, 900)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 500
    bar = controller.instance().relation_bar
    at = [QtCore.QPoint(0, 0)]
    K._pointer = lambda: at[0]  # the real pointer is left alone
    seen, typed = [], [None]

    def answer():
        box = app.activeModalWidget()
        if box is None or box.objectName() != K.VALUE_DIALOG:
            return
        edit = box.findChild(QtWidgets.QAbstractSpinBox, "labelEdit")
        seen.append((box.frameGeometry(), box.findChild(QtWidgets.QCheckBox).isChecked()))
        if len(seen) == 1:
            shot("dimension_value")
            box.grab().save(os.path.join(OUT, "dimension_box.png"))
        if typed[0]:
            edit.findChild(QtWidgets.QLineEdit).setText(typed[0])
        box.findChild(QtWidgets.QDialogButtonBox).button(
            QtWidgets.QDialogButtonBox.Ok).click()

    timer = QtCore.QTimer(mw)
    timer.timeout.connect(answer)
    timer.start(150)

    def mouse(kind, p, mods=Qt.NoModifier):
        view = Gui.ActiveDocument.ActiveView
        area = view.graphicsView()
        port = area.viewport()
        ratio = port.devicePixelRatio()
        x, y = view.getPointOnViewport(V(p[0], p[1], 0))
        pos = QtCore.QPointF(x / ratio, port.height() - y / ratio)
        at[0] = port.mapToGlobal(pos.toPoint())
        button = Qt.NoButton if kind == E.MouseMove else Qt.LeftButton
        app.sendEvent(port, QtGui.QMouseEvent(
            kind, pos, QtCore.QPointF(at[0]), button,
            Qt.LeftButton if kind == E.MouseButtonPress else Qt.NoButton, mods))

    def click(p):
        mouse(E.MouseMove, (p[0] + 0.4, p[1] + 0.4))
        yield 60
        mouse(E.MouseMove, p)
        yield 90
        mouse(E.MouseButtonPress, p)
        mouse(E.MouseButtonRelease, p)
        yield 200

    doc = App.newDocument()
    body = doc.addObject("PartDesign::Body", "Body")

    def fresh():
        if Gui.ActiveDocument.getInEdit():
            Gui.runCommand("Sketcher_StopOperation")
            workflow.leave_sketch()
            yield 200
        s = body.newObject("Sketcher::SketchObject", "S")
        s.addGeometry([
            Part.LineSegment(V(-40, -20, 0), V(10, 5, 0)),
            Part.LineSegment(V(-40, 30, 0), V(20, 30, 0)),
            Part.Circle(V(40, -15, 0), V(0, 0, 1), 9),
            Part.ArcOfCircle(Part.Circle(V(35, 25, 0), V(0, 0, 1), 8), 0, 2),
            Part.Circle(V(-20, -35, 0), V(0, 0, 1), 5)], False)
        doc.recompute()
        Gui.ActiveDocument.setEdit(s)
        Gui.ActiveDocument.ActiveView.viewTop()
        Gui.SendMsgToActiveView("ViewFit")
        seen.clear()
        yield 400
        return s

    # the last spot in each list is on empty space and places the dimension
    cases = [
        ("two circles, pointer left", [(49, -15), (-20, -30), (-45, -25)], ("DistanceY", 20)),
        ("two circles, pointer below", [(49, -15), (-20, -30), (10, -45)], ("DistanceX", 60)),
        ("circle and line", [(49, -15), (0, 30), (55, 5)], ("Distance", 45)),
        ("point and arc", [(10, 5), (35 + 8 * 0.8776, 25 + 8 * 0.4794), (20, 42)],
         ("DistanceX", 25)),
        ("one circle", [(49, -15), (58, -5)], ("Diameter", 18)),
        ("two lines", [(-15, -7.5), (0, 30), (15, 18)], ("Angle", 0.4636)),
    ]
    for name, spots, want in cases:
        s = yield from fresh()
        Gui.runCommand("Sketcher_Dimension")
        yield 150
        for spot in spots:
            yield from click(spot)
        yield 200
        got = [(c.Type, round(c.Value, 4)) for c in s.Constraints]
        check(name, len(got) == 1 and got[0][0] == want[0] and abs(got[0][1] - want[1]) < 1e-3, got)
        gap = seen[0][0].topLeft() - at[0] if seen else None
        if seen and gap.x() < 0:  # moved left only as far as the edge of the screen demands
            edge = QtGui.QGuiApplication.screenAt(at[0]).availableGeometry().right()
            if abs(seen[0][0].right() - edge) <= 2:
                gap.setX(16)
        check("  value beside the pointer", gap is not None and len(seen) == 1
              and abs(gap.x()) < 40 and not seen[0][0].contains(at[0])
              and min(abs(gap.y()), abs(seen[0][0].bottom() - at[0].y())) < 50, (gap, at[0], seen))

    s = yield from fresh()
    app_mods, K.QtWidgets = K.QtWidgets, type("Q", (), {
        "QApplication": type("A", (), {"keyboardModifiers": staticmethod(lambda: Qt.ShiftModifier)}),
        "QCheckBox": QtWidgets.QCheckBox, "QLabel": QtWidgets.QLabel})
    Gui.runCommand("Sketcher_Dimension")
    yield 150
    for spot in [(49, -15), (-20, -30), (10, -45)]:
        yield from click(spot)
    K.QtWidgets = app_mods
    yield 200
    check("Shift measures the gap", [round(c.Value, 2) for c in s.Constraints] == [49.25],
          [(c.Type, c.Value) for c in s.Constraints])

    s = yield from fresh()
    typed[0] = "72 mm"
    Gui.runCommand("Sketcher_Dimension")
    yield 150
    for spot in [(0, 30), (4, 42)]:
        yield from click(spot)
    yield 200
    line = s.Geometry[1]
    check("typed value drives the line", abs(line.length() - 72) < 1e-6
          or len(s.Constraints) == 1 and abs(s.Constraints[0].Value - 72) < 1e-6,
          (line.length(), [(c.Type, c.Value) for c in s.Constraints]))
    typed[0] = None

    # over-defined: becomes driven
    s = yield from fresh()
    s.addConstraint([Sketcher.Constraint("Horizontal", 1), Sketcher.Constraint("Distance", 1, 60)])
    yield 400
    Gui.runCommand("Sketcher_Dimension")
    yield 150
    for spot in [(-40, 30), (20, 30), (-5, 42)]:
        yield from click(spot)
    yield 200
    check("one too many is driven", s.ConstraintCount == 3 and not s.Constraints[2].Driving
          and s.solve() == 0 and seen and seen[0][1],
          (s.ConstraintCount, [(c.Type, c.Driving) for c in s.Constraints], s.solve(), seen))
    Gui.runCommand("Sketcher_StopOperation")
    yield 200

    # from the relation bar, with the selection made before
    s = yield from fresh()
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(s, "Edge2")
    bar.update_now(True)
    check("bar offers the dimension", bar.isVisible() and bar.dimension_button.isVisible())
    shot("dimension_bar")
    bar.dimension_button.click()
    yield 300
    yield from click((4, 42))
    yield 200
    check("dimension from the bar", s.ConstraintCount == 1
          and abs(s.Constraints[0].Value - 60) < 1e-6, [(c.Type, c.Value) for c in s.Constraints])
    Gui.runCommand("Sketcher_StopOperation")
    timer.stop()


THEME = os.environ.get("FEATUREFLOW_THEME", "FeatureFlow Dark")


def full_shot(name):
    """Like shot(), with the 3D view, which a plain grab leaves empty."""
    if HIDDEN:
        return shot(name)
    mw = Gui.getMainWindow()
    picture = mw.grab()
    area = Gui.ActiveDocument.ActiveView.graphicsView()
    port = area.viewport()
    scene = os.path.join(OUT, "scene.png")
    Gui.ActiveDocument.ActiveView.saveImage(scene, port.width() * 2, port.height() * 2, "Current")
    if picture.width():
        painter = QtGui.QPainter(picture)
        at = port.mapTo(mw, QtCore.QPoint(0, 0))
        painter.drawImage(QtCore.QRect(at, port.size()), QtGui.QImage(scene))
        for child in mw.findChildren(QtWidgets.QWidget, options=Qt.FindDirectChildrenOnly):
            if child.isVisible() and child.objectName().startswith(
                    ("FeatureFlow_C", "FeatureFlow_R", "OverlayRight")) and not isinstance(
                    child, QtWidgets.QDockWidget):
                painter.drawPixmap(child.pos(), child.grab())
        painter.end()
    picture.save(os.path.join(OUT, name + ".png"))


def print_steps():
    """The print check: what it finds, the tour, the repairs and the way a part is laid down."""
    from freecad.FeatureFlow import controller, printing, printpanel

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    printing.set_printer(.4, .2, "pla")

    def sketch_on(body, height, *boxes):
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        sketch.Placement = App.Placement(V(0, 0, height), App.Rotation())
        for box in boxes:
            rectangle(sketch, *box)
        return sketch

    def pad(body, height, length, *boxes):
        new = body.newObject("PartDesign::Pad", "Pad")
        new.Profile, new.Length = sketch_on(body, height, *boxes), length
        return new

    def waited():
        for _i in range(100):
            yield 100
            if panel.report is not None and panel._state is not None and not panel._busy:
                break
        yield 300

    def flown():
        for _i in range(100):
            yield 100
            if not panel.view.flying():
                break
        yield 200

    def kinds(report):
        return sorted(f.kind for f in report.findings)

    # a bracket: an arm that sticks out, a thin rib, a small hole and a round bottom edge
    doc = App.newDocument("Bracket")
    body = doc.addObject("PartDesign::Body", "Body")
    pad(body, 0, 4, (0, 0, 30, 30))
    pad(body, 4, 26, (0, 0, 8, 30))
    pad(body, 30, 5, (0, 0, 28, 30))
    rib = pad(body, 35, 12, (2, 2, 20, .6))
    for constraint in (("Horizontal", 0), ("Horizontal", 2), ("Vertical", 1), ("Vertical", 3),
                       ("DistanceY", 1, 1, 1, 2, .6)):
        rib.Profile[0].addConstraint(Sketcher.Constraint(*constraint))
    hole = body.newObject("PartDesign::Pocket", "Pocket")
    circle = body.newObject("Sketcher::SketchObject", "Sketch")
    circle.Placement = App.Placement(V(0, 0, 35), App.Rotation())
    circle.addGeometry(Part.Circle(V(20, 20), V(0, 0, 1), .6))
    circle.addConstraint(Sketcher.Constraint("Diameter", 0, 1.2))
    hole.Profile, hole.Type = circle, "ThroughAll"
    doc.recompute()
    check("test part", body.Shape.isValid() and len(body.Shape.Solids) == 1, body.Shape.Volume)
    before = body.Shape.Volume
    Gui.runCommand("Std_ViewIsometric")
    Gui.runCommand("Std_ViewFitAll")
    Gui.runCommand("FeatureFlow_Print_check")
    yield 200
    panel = c.printing()
    yield from waited()
    check("tab and panel open", c.ribbon.current() == "print" and panel.isVisible()
          and c.context() == "print")
    noicon = [b.command for b in c.ribbon.stack.currentWidget().findChildren(QtWidgets.QToolButton)
              if hasattr(b, "command") and b.icon().isNull()]
    check("icons", not noicon, noicon)
    report = panel.report
    check("finds all", kinds(report) == ["hole", "overhang", "wall"], kinds(report))
    arm = next(f for f in report.findings if f.kind == "overhang")
    check("the arm is the worst", report.findings[0] is arm and arm.bad)
    check("how far", abs(arm.value - 20) < .3, arm.value)
    check("better position", report.better is not None and report.better[1] < 10, report.better)
    check("nothing hidden in the part", body.ViewObject.Visibility and panel.view.shown())
    shot("print_all")
    check("layer height", panel.layer_field.text().replace(",", ".") == "0.2 mm", panel.layer_field.text())

    camera = Gui.ActiveDocument.ActiveView.getCameraNode()
    start = camera.position.getValue().getValue()
    Gui.runCommand("FeatureFlow_Print_next")
    yield from flown()
    check("goes to the first spot", panel.current is arm and not panel.view.flying()
          and camera.position.getValue().getValue() != start)
    sight = V(0, 0, -1)
    sight = App.Rotation(*camera.orientation.getValue().getValue()).multVec(sight)
    check("looks at an overhang from below", sight.z > .1, sight)
    side = App.Rotation(*camera.orientation.getValue().getValue()).multVec(V(1, 0, 0))
    check("the bed is level", abs(side.z) < 1e-3, side)
    x, y = Gui.ActiveDocument.ActiveView.getPointOnViewport(V(*map(float, arm.center)))
    wide, high = Gui.ActiveDocument.ActiveView.getSize()
    check("the spot is in the middle", abs(x / wide - .5) < .05 and abs(y / high - .5) < .05, (x, y))
    check("sign", panel.view.sign.isVisible() and panel.view.sign.text == printing.title(arm))
    shot("print_spot")

    check("offers a chamfer", panel.offer is not None, panel.offer and panel.offer[0])
    panel.repair()
    yield from waited()
    check("chamfer", kinds(panel.report) == ["hole", "wall"] and body.Tip == hole
          and any(o.TypeId == "PartDesign::Chamfer" for o in body.Group) and body.Shape.Volume > before + 4000, kinds(panel.report))
    check("the part can be seen", body.Tip.Visibility and [
        o.Name for o in body.Group if o.isDerivedFrom("PartDesign::Feature") and o.Visibility]
        == [body.Tip.Name])
    check("goes on by itself", panel.current is not None and panel.current.kind == "wall"
          and panel._message, panel._message)
    yield from flown()
    shot("print_chamfer")
    doc.undo()
    doc.recompute()
    yield 1200
    yield from waited()
    check("undo brings it back", kinds(panel.report) == ["hole", "overhang", "wall"]
          and abs(body.Shape.Volume - before) < 1e-6,
          (kinds(panel.report), body.Shape.Volume - before, panel.report.seconds))
    doc.redo()
    doc.recompute()
    yield 1200
    yield from waited()
    check("redo", kinds(panel.report) == ["hole", "wall"], kinds(panel.report))
    wall = next(f for f in panel.report.findings if f.kind == "wall")
    check("wall thickness", abs(wall.value - .6) < 1e-3 and wall.limit == 3 * .4, wall.value)
    panel.go(wall)
    yield from flown()
    shot("print_wall")
    panel.repair()
    yield from waited()
    check("wall is thicker now", kinds(panel.report) == ["hole"]
          and abs(rib.Profile[0].Constraints[-1].Value - 1.2) < 1e-9)
    panel.edit()
    yield 800
    feature = Gui.ActiveDocument.getInEdit()
    check("opens the feature of the hole", feature is not None and feature.Object == hole)
    Gui.ActiveDocument.resetEdit()
    yield 1500
    yield from waited()
    check("back in the print check", c.preparing() and panel.current is not None)
    check("hole offers its number", panel.offer is not None and panel.current.kind == "hole")
    panel.accept()
    yield 200
    check("fine as it is", not panel.report.open() and panel.report.findings)
    panel._recheck()
    yield from waited()
    check("stays accepted", not panel.report.open())
    panel.go(panel.report.findings[0])
    panel.accept()
    check("and back", len(panel.report.open()) == 1)
    panel.repair()
    yield from waited()
    check("hole", not panel.report.findings and abs(circle.Constraints[-1].Value - 2) < 1e-9,
          kinds(panel.report))
    shot("print_ready")

    # changing the model by hand is noticed
    rib.Length = 14
    doc.recompute()
    yield 1500
    yield from waited()
    check("follows the model", panel.report.signature == panel.piece().signature())

    # the printer: a coarse nozzle needs thicker walls
    printing.set_printer(.8, .4)
    panel._recheck()
    yield from waited()
    check("other nozzle", "wall" in kinds(panel.report), kinds(panel.report))
    printing.set_printer(.4, .2)

    # a rounded bottom edge, a long bridge and a face laid on the bed
    doc = App.newDocument("Box")
    body = doc.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "Box")
    box.Length, box.Width, box.Height = 60, 30, 30
    slot = body.newObject("PartDesign::SubtractiveBox", "Slot")
    slot.Length, slot.Width, slot.Height = 40, 40, 20
    slot.Placement.Base = V(10, -5, 0)
    doc.recompute()
    names = [f"Edge{i}" for i, e in enumerate(slot.Shape.Edges, 1)
             if e.BoundBox.ZMax < 1e-6 and e.BoundBox.YLength < 1e-6 and e.BoundBox.YMin < 1e-6
             ] + [f"Edge{i}" for i, e in enumerate(slot.Shape.Edges, 1) if e.BoundBox.ZMax < 1e-6
                  and e.BoundBox.XLength < 1e-6 and (e.BoundBox.XMin < 1e-6
                                                     or e.BoundBox.XMin > 59)]
    fillet = body.newObject("PartDesign::Fillet", "Fillet")
    fillet.Base, fillet.Radius = (slot, names), 4
    doc.recompute()
    yield 600
    panel.check()
    yield from waited()
    check("another document", panel.report.piece.obj == body)
    check("bridge and rounding", kinds(panel.report).count("bridge") == 1
          and {f.note for f in panel.report.findings if f.kind == "overhang"} == {"round"},
          [(f.kind, f.note, f.value) for f in panel.report.findings])
    bridge = next(f for f in panel.report.findings if f.kind == "bridge")
    check("span", abs(bridge.value - 40) < .5 and bridge.bad, bridge.value)
    panel.go(bridge)
    yield from flown()
    shot("print_bridge")
    panel.repair()
    yield from waited()
    check("chamfers shorten the bridge", "bridge" not in kinds(panel.report), kinds(panel.report))
    count = len(kinds(panel.report))
    if panel.report.findings:
        panel.go(next(f for f in panel.report.findings if f.note == "round"))
        check("offers a chamfer for the rounding", panel.offer is not None)
        panel.repair()
        yield from waited()
        check("no rounding left", not any(f.note == "round" for f in panel.report.findings)
              and fillet.Suppressed and body.Shape.isValid(), (count, kinds(panel.report)))
    Gui.Selection.clearSelection()
    end = next(i for i, f in enumerate(body.Shape.Faces, 1)
               if f.CenterOfMass.x > 59.99 and f.Area > 500)
    Gui.Selection.addSelection(doc.Name, "Body", f"{body.Tip.Name}.Face{end}")
    Gui.runCommand("FeatureFlow_Print_face")
    yield 300
    yield from waited()
    check("face on the bed", (V(*panel.report.up) - V(-1, 0, 0)).Length < 1e-6, panel.report.up)
    check("way box", panel.way_box.currentData() == "-x")
    for ending in ("stl", "3mf"):
        path = os.path.join(OUT, "box." + ending)
        made = printing.save(panel.piece(), path)
        check("saved " + ending, os.path.getsize(path) > 500)
    size = made.BoundBox
    check("saved as it lies", abs(size.ZMin) < 1e-6 and abs(size.ZLength - 60) < 1e-3
          and made.isSolid(), size)
    path = os.path.join(OUT, "print.FCStd")
    doc.saveAs(path)
    App.closeDocument(doc.Name)
    yield 600
    check("nothing left of the closed document", not panel.view.shown()
          or panel.report.piece.alive())
    doc = App.openDocument(path)
    yield 600
    panel.check()
    yield from waited()
    check("position is saved", panel.way_box.currentData() == "-x")
    body = panel.report.piece.obj
    volume = body.Shape.Volume
    for o in body.Group:
        o.touch()
    doc.recompute()
    check("repaired features can be calculated anew", abs(body.Shape.Volume - volume) < 1e-6
          and body.Shape.isValid() and not any("Invalid" in o.State for o in body.Group)
          and sum(o.TypeId == "PartDesign::Chamfer" for o in body.Group) == 2,
          [(o.Name, o.State) for o in body.Group])
    doc.getObject("Box").Width = 32
    doc.recompute()
    check("and follow a change", body.Shape.isValid() and body.Shape.Volume > volume
          and not any("Invalid" in o.State for o in body.Group),
          [(o.Name, o.State) for o in body.Group])

    # an imported part: a recess that faces down, a thin floor, a gap; checked, not repaired
    doc = App.newDocument("Import")
    block = Part.makeBox(40, 30, 12).cut(Part.makeCylinder(5, 6, V(10, 15, 0)))
    block = block.cut(Part.makeCylinder(2.75, 20, V(10, 15, 0)))
    block = block.cut(Part.makeBox(10, 20, 11.6, V(20, 5, .4))).cut(
        Part.makeBox(.15, 20, 20, V(35, 5, 5)))
    doc.addObject("Part::Feature", "Block").Shape = block
    doc.recompute()
    yield 500
    panel.check()
    yield from waited()
    found = {f.kind: f for f in panel.report.findings}
    check("imported part", set(found) == {"overhang", "floor", "gap"}
          and found["overhang"].note == "seat", kinds(panel.report))
    check("sizes", abs(found["floor"].value - .4) < 1e-3 and abs(found["gap"].value - .15) < 1e-3)
    check("nothing to click", all(printing.repair(panel.report, f) is None
                                  for f in panel.report.findings))
    panel.go(found["overhang"])
    yield from flown()
    shot("print_seat")

    # a shaft in a hole, as parts of an assembly that is turned
    doc = App.newDocument("Fit")
    asm = doc.addObject("Assembly::AssemblyObject", "Assembly")
    asm.Placement = App.Placement(V(5, 5, 5), App.Rotation(V(1, 0, 0), 90))
    shaft = asm.newObject("Part::Cylinder", "Shaft")
    shaft.Radius, shaft.Height = 5, 30
    ring = asm.newObject("Part::Feature", "Ring")
    ring.Shape = Part.makeBox(20, 20, 10, V(-10, -10, 5)).cut(Part.makeCylinder(5.05, 40))
    doc.recompute()
    yield 500
    Gui.Selection.clearSelection()
    panel._piece = next(p for p in printing.pieces() if p.obj == shaft)
    panel.check()
    yield from waited()
    fit = [f for f in panel.report.findings if f.kind == "fit"]
    check("fit", len(fit) == 1 and abs(fit[0].value - .1) < 1e-6 and fit[0].note == "Ring",
          kinds(panel.report))
    check("two parts to choose from", panel.piece_box.count() == 2)
    panel.go(fit[0])
    yield from flown()
    shot("print_fit")
    panel.repair()
    yield from waited()
    check("thinner shaft", abs(shaft.Radius.Value - (5.05 - .15)) < 1e-6, shaft.Radius)
    page = panel._scroll.widget()
    check("panel shows everything",
          page.minimumSizeHint().width() <= panel._scroll.viewport().width())
    c.ribbon.show_tab("features")
    yield 200
    check("closes with its tab", not panel.isVisible() and not panel.view.shown()
          and not panel.view.sign.isVisible())
    Gui.activateWorkbench("PartDesignWorkbench")
    yield 500


def theme_scene():
    Gui.getMainWindow().raise_()
    Gui.getMainWindow().activateWindow()
    from freecad.FeatureFlow import workflow

    Gui.activateWorkbench("FeatureFlowWorkbench")
    doc = App.newDocument("Halter")
    body = workflow.ensure_body()
    base = body.newObject("Sketcher::SketchObject", "Grundriss")
    rectangle(base, 0, 0, 80, 50)
    pad = body.newObject("PartDesign::Pad", "Platte")
    pad.Profile, pad.Length = base, 12
    base.Visibility = False
    doc.recompute()
    hole = body.newObject("Sketcher::SketchObject", "Bohrungen")
    hole.AttachmentOffset = App.Placement(V(0, 0, 12), App.Rotation())
    hole.Placement = App.Placement(V(0, 0, 12), App.Rotation())
    for x in (15, 65):
        hole.addGeometry(Part.Circle(V(x, 25), V(0, 0, 1), 7))
    pocket = body.newObject("PartDesign::Pocket", "Schnitt")
    pocket.Profile, pocket.Type = hole, 1
    hole.Visibility = False
    doc.recompute()
    Gui.ActiveDocument.ActiveView.viewIsometric()
    Gui.SendMsgToActiveView("ViewFit")
    return doc, pad, hole


def check_theme():
    prefs = App.ParamGet("User parameter:BaseApp/Preferences")
    main = prefs.GetGroup("MainWindow")
    check("theme is set", main.GetString("Theme") == THEME, main.GetString("Theme"))
    sheet = QtWidgets.QApplication.instance().styleSheet() or Gui.getMainWindow().styleSheet()
    check("style sheet loaded", "FeatureFlow_RelationBar" in sheet, len(sheet))
    left = sorted(set(re.findall(r"@[A-Z]\w+", re.sub(r"/\*.*?\*/", "", sheet, flags=re.S))))
    check("no color left open", not left, left)
    want = "#24272c" if "Dark" in THEME else "#f4f6f8"
    check("colors are ours", want in sheet.lower())


def check_icons(everywhere):
    from freecad.FeatureFlow import catalog, icons

    style = THEME.split()[1]
    check("icons fit the background", icons.variant() == style, icons.variant())
    names = {i[0] for _k, _t, groups in catalog.TABS for g in groups for i in g}
    names |= {n for _k, _t, groups in catalog.TABS for g in groups for i in g if len(i) > 2
              for n, _l in i[2]}
    missing = []
    for name in sorted(names):
        command = catalog.command(name)
        pixmap = command.getInfo().get("pixmap") if command else ""
        if command and not any(n and os.path.exists(f"{icons.ROOT}/{style}/{n}.svg")
                               for n in (name, pixmap)):
            missing.append(name)
    check("every ribbon button has a modern icon", not missing, missing)
    paths = QtCore.QDir.searchPaths("icons")
    check("FreeCAD uses the icons" if everywhere else "FreeCAD's own icons are untouched",
          ("/modern/" in paths[0]) == everywhere, paths[0])
    if everywhere:
        ours = QtGui.QIcon(f"{icons.ROOT}/{style}/document-new.svg").pixmap(64, 64).toImage().scaled(64, 64)
        shown = Gui.getIcon("document-new").pixmap(64, 64).toImage().scaled(64, 64)
        same = shown.pixelColor(12, 32).name(QtGui.QColor.HexArgb), ours.pixelColor(12, 32).name(QtGui.QColor.HexArgb)
        check("FreeCAD draws our icon", same[0] == same[1], same)


def theme_steps():
    """Choose the theme in FreeCAD's preferences, as a user does."""
    mw = Gui.getMainWindow()
    mw.resize(1500, 900)
    found = []

    def choose():
        box = QtWidgets.QApplication.activeModalWidget()
        combo = box.findChild(QtWidgets.QComboBox, "themesCombobox") if box else None
        if combo is None:
            return
        found.append([combo.itemText(i) for i in range(combo.count())])
        combo.setCurrentText(THEME)
        combo.activated.emit(combo.currentIndex())
        box.findChild(QtWidgets.QDialogButtonBox).button(
            QtWidgets.QDialogButtonBox.Ok).click()

    timer = QtCore.QTimer(mw)
    timer.timeout.connect(choose)
    timer.start(400)
    Gui.showPreferences("General", 0)
    timer.stop()
    yield 1500
    check("theme is offered", found and THEME in found[0], found)
    check_theme()
    doc, pad, hole = theme_scene()
    yield 900
    check_icons(False)
    full_shot("theme_part")
    Gui.ActiveDocument.setEdit(pad)
    yield 1200
    full_shot("theme_feature")
    Gui.Control.closeDialog()
    Gui.ActiveDocument.resetEdit()
    yield 500
    Gui.ActiveDocument.setEdit(hole)
    yield 1200
    Gui.Selection.addSelection(hole, "Edge1")
    yield 400
    full_shot("theme_sketch")
    App.saveParameter()
    import shutil
    shutil.copy(os.path.join(App.getUserConfigDir(), "user.cfg"), OUT)


def theme_restart_steps():
    """Started with the settings saved by theme_steps."""
    Gui.getMainWindow().resize(1500, 900)
    yield 300
    check_theme()
    check_icons(True)
    doc, pad, hole = theme_scene()
    yield 900
    full_shot("theme_restart")
    Gui.ActiveDocument.setEdit(pad)
    yield 1000
    full_shot("restart_feature")
    Gui.Control.closeDialog()
    Gui.ActiveDocument.resetEdit()
    yield 400
    Gui.ActiveDocument.setEdit(hole)
    yield 1000
    Gui.Selection.addSelection(hole, "Edge1")
    yield 400
    full_shot("restart_sketch")
    Gui.ActiveDocument.resetEdit()
    yield 400
    for tab in ("assembly", "drawing"):
        from freecad.FeatureFlow import controller
        controller.instance().ribbon.show_tab(tab)
        yield 400
        shot("restart_" + tab)


def corner_steps():
    from freecad.FeatureFlow import controller, corner as K, workflow

    mw = Gui.getMainWindow()
    mw.resize(1500, 900)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 500
    c = controller.instance()
    k = c.corner
    asked = []
    K.confirm_discard = lambda: asked.append(1) or True
    doc = App.newDocument()
    body = workflow.ensure_body()
    plane = [o for o in body.Origin.OriginFeatures if o.Name.startswith("XY")][0]
    yield 600
    mw.activateWindow()
    check("hidden when idle", not k.isVisible())
    check("icons exist", not any(Gui.getIcon(n) is None or Gui.getIcon(n).isNull()
                                 for n in ("edit_OK", "edit_Cancel", "Sketcher_LeaveSketch")))

    def start():
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(plane)
        Gui.runCommand("FeatureFlow_ExtrudeBoss")

    sketches = lambda: [o for o in doc.Objects if workflow.is_sketch(o)]
    start()
    yield 1300
    k.refresh()
    area = Gui.ActiveDocument.ActiveView.graphicsView()
    spot = area.mapFromGlobal(k.mapToGlobal(k.rect().center()))
    check("shown in the sketch", k.isVisible() and k.accept_button.isVisible()
          and k.cancel_button.isVisible())
    check("top of the 3D view, right half", area.rect().contains(spot) and spot.y() < 80
          and spot.x() > area.width() * 0.4, (spot.x(), spot.y(), area.width()))
    shot("corner_sketch")
    # cancel a new sketch: it goes, and the waiting boss does not start
    rectangle(workflow.edited_sketch(), 0, 0, 5, 5)
    k.cancel_button.click()
    yield 1300
    check("X discards the new sketch", asked and not sketches()
          and workflow.edited_sketch() is None, [o.Name for o in doc.Objects])
    check("X stops the waiting feature", not Gui.Control.activeDialog())
    # accept: leaves and goes on to the boss
    start()
    yield 1300
    rectangle(workflow.edited_sketch(), 0, 0, 40, 30)
    doc.recompute()
    k.refresh()
    k.accept_button.click()
    yield 1600
    pads = lambda: [o for o in doc.Objects if o.TypeId == "PartDesign::Pad"]
    check("exit goes on to the boss", len(pads()) == 1 and Gui.Control.activeDialog())
    k.refresh()
    check("tick and X in the feature", k.isVisible() and k.accept_button.isVisible()
          and k.cancel_button.isVisible())
    shot("corner_feature")
    k.cancel_button.click()
    yield 1000
    check("X cancels the feature", not pads() and len(sketches()) == 1
          and not Gui.Control.activeDialog(), [o.Name for o in doc.Objects])
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(sketches()[0])
    Gui.runCommand("FeatureFlow_ExtrudeBoss")
    yield 1000
    k.refresh()
    k.accept_button.click()
    yield 1000
    check("tick accepts the feature", len(pads()) == 1 and not Gui.Control.activeDialog()
          and abs(body.Shape.Volume - 12000) < 1e-3)
    k.refresh()
    check("gone afterwards", not k.isVisible())
    # changes to an existing sketch are taken back, the solid stays
    sketch = sketches()[0]
    count, limits = sketch.GeometryCount, len(sketch.Constraints)
    Gui.ActiveDocument.setEdit(sketch)
    yield 1300
    rectangle(sketch, 5, 5, 10, 10)
    doc.recompute()
    k.refresh()
    k.cancel_button.click()
    yield 1300
    check("X restores an existing sketch", sketch.GeometryCount == count
          and len(sketch.Constraints) == limits and workflow.edited_sketch() is None,
          (sketch.GeometryCount, len(sketch.Constraints)))
    check("solid intact", abs(body.Shape.Volume - 12000) < 1e-3 and pads()[0].isValid(),
          body.Shape.Volume)
    names = list(doc.UndoNames)
    doc.undo()
    yield 300
    check("discard can be undone", sketch.GeometryCount == count + 4,
          (sketch.GeometryCount, names))
    doc.redo()
    yield 300
    check("and redone", sketch.GeometryCount == count, sketch.GeometryCount)
    asked.clear()
    Gui.ActiveDocument.setEdit(sketch)
    yield 1200
    k.refresh()
    k.cancel_button.click()
    yield 900
    check("no question without changes", not asked and workflow.edited_sketch() is None)



def layout_steps():
    """FreeCAD's window is tidy during a session and as before afterwards."""
    from freecad.FeatureFlow import controller, layout, settings, workflow

    mw = Gui.getMainWindow()
    mw.resize(1500, 900)
    shown = App.ParamGet("User parameter:BaseApp/MainWindow/Toolbars")
    floating = App.ParamGet("User parameter:BaseApp/MainWindow/DockWindows/OverlayRight")
    dock = lambda name: mw.findChild(QtWidgets.QDockWidget, name)

    def bars():
        return {b.objectName(): b.geometry().getRect() for b in mw.findChildren(QtWidgets.QToolBar)
                if b.isVisible() and b.height() > 5 and b.width() > 5}

    def doubles():
        return sorted(set(bars()) & layout.DOUBLES)

    def stored():
        return {n: shown.GetBool(n) for n in shown.GetBools()}

    # Visit the workbenches once, so that FreeCAD has stored its own defaults.
    for name in ("SketcherWorkbench", "AssemblyWorkbench", "PartDesignWorkbench"):
        Gui.activateWorkbench(name)
        yield 400
    before, saved, list_before = bars(), stored(), floating.GetString("Widgets")
    corner = mw.corner(Qt.BottomLeftCorner)
    was_floating = "Tasks" in list_before
    # A tab behind another keeps an old size, so ask the one in front.
    left = lambda: [dock(n).width() for n in ("Model", "Tasks")
                    if not dock(n).visibleRegion().isEmpty()][0]
    width = left()
    area = mw.dockWidgetArea(dock("Tasks"))
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 1000
    check("only one bar above", not doubles(), bars())
    ribbon = controller.instance().ribbon
    check("no row of toolbars above", not bars(), bars())
    check("file and undo in the command bar", all(
        b.isVisible() and not b.icon().isNull() for b in [ribbon.bench, *ribbon.quick.values()]))
    menu = ribbon.bench.menu()
    menu.aboutToShow.emit()
    names = [a.objectName() for a in menu.actions()]
    check("workbenches", "PartDesignWorkbench" in names and "TestWorkbench" not in names
          and [a.objectName() for a in menu.actions() if a.isChecked()] == ["FeatureFlowWorkbench"],
          names)
    named = ribbon.bench.toolButtonStyle() == Qt.ToolButtonTextBesideIcon
    mw.resize(950, 900)
    yield 300
    check("its name makes room in a narrow window", named
          and ribbon.bench.toolButtonStyle() == Qt.ToolButtonIconOnly, mw.width())
    mw.resize(1500, 900)
    yield 300
    check("and returns", ribbon.bench.toolButtonStyle() == Qt.ToolButtonTextBesideIcon)
    next(a for a in menu.actions() if a.objectName() == "FemWorkbench").trigger()
    yield 1500
    there = bars()
    check("to FEM with all its toolbars", Gui.activeWorkbench().name() == "FemWorkbench"
          and not ribbon.isVisible() and {"Workbench", "File", "Solve"} <= set(there), there)
    box = mw.findChild(QtWidgets.QToolBar, "Workbench").findChild(QtWidgets.QComboBox)
    box.activated.emit(box.findText("FeatureFlow"))
    yield 1000
    check("and back", Gui.activeWorkbench().name() == "FeatureFlowWorkbench"
          and ribbon.isVisible() and not bars(), bars())
    check("commands have their icons", not [n for n in Gui.listCommands() if n.startswith(
        "FeatureFlow_") and n.startswith(("FeatureFlow_Sim", "FeatureFlow_Export"))
        and not os.path.exists(Gui.Command.get(n).getInfo()["pixmap"])
        and Gui.Command.get(n).getInfo()["pixmap"].startswith("F")])
    extra = mw.addToolBar("Other addon")  # the small bar of another addon, added late
    extra.setObjectName("OtherAddon")
    clicks = []
    button = extra.addAction("Other")
    button.triggered.connect(lambda: clicks.append(1))
    extra.show()
    controller.instance().layout.refresh()
    ribbon.show_guests(controller.instance().layout.guests())
    yield 300
    check("other addon's button moves along", not bars() and [
        a for a, _b in ribbon._guests] == [button], bars())
    ribbon._guests[0][1].click()
    check("and works", clicks == [1])
    if was_floating:
        check("tasks beside the model", dock("Tasks") in mw.tabifiedDockWidgets(dock("Model")))
        check("model tree in front", not dock("Model").visibleRegion().isEmpty())
    doc, pad, hole = theme_scene()
    yield 600
    doc.UndoMode = 1
    for name in ("One", "Two"):
        doc.openTransaction(name)
        doc.addObject("App::VarSet", name)
        doc.commitTransaction()
    ribbon.refresh()
    undo = ribbon.quick["Std_Undo"]
    undo.menu().aboutToShow.emit()
    steps = [a.text() for a in undo.menu().actions()]
    check("undo names its steps", undo.isEnabled() and steps[:2] == ["Two", "One"], steps)
    undo.menu().actions()[1].trigger()
    yield 300
    check("undo goes back two steps", not doc.getObject("One") and not doc.getObject("Two")
          and doc.RedoCount == 2, doc.RedoNames)
    Gui.ActiveDocument.setEdit(pad)
    yield 1000
    check("no doubles in a feature", not doubles(), doubles())
    if was_floating:
        check("tasks in front", not dock("Tasks").visibleRegion().isEmpty())
        check("tasks at full height", dock("Tasks").height() > 600, dock("Tasks").height())
    bars_there = [b for b in mw.findChildren(QtWidgets.QTabBar, options=Qt.FindDirectChildrenOnly)
                  if b.isVisible() and b.geometry().intersects(mw.rect())]
    check("no empty tab bar", all(b.count() for b in bars_there), [b.count() for b in bars_there])
    full_shot("layout_feature")
    Gui.Control.closeDialog()
    Gui.ActiveDocument.resetEdit()
    yield 700
    if was_floating:
        check("model tree returns", not dock("Model").visibleRegion().isEmpty())
    Gui.ActiveDocument.setEdit(hole)
    yield 1000
    check("no doubles in a sketch", not doubles(), doubles())
    yield 900
    scroll = [a.verticalScrollBar().maximum() for a in dock("Tasks").findChildren(QtWidgets.QScrollArea)]
    check("sketch panel fits without scrolling", not any(scroll) or not was_floating, scroll)
    full_shot("layout_sketch")
    Gui.ActiveDocument.resetEdit()
    yield 800
    check("stored toolbars unchanged", all(stored().get(k) == v for k, v in saved.items()),
          {k: v for k, v in saved.items() if stored().get(k) != v})

    c = controller.instance()
    for name in ("Toolbars", "Tasks"):
        settings.put(name, False)
    c.apply_settings()
    yield 700
    check("options bring the toolbars back", {"View", "File", "Edit", "Workbench",
                                              "OtherAddon"} <= set(bars()), bars())
    check("nothing twice then", not hasattr(c.ribbon, "quick") and not c.ribbon._guests)
    mw.removeToolBar(extra)
    extra.deleteLater()
    check("options bring the panel back", floating.GetString("Widgets") == list_before)
    for name in ("Toolbars", "Tasks"):
        settings.put(name, True)
    c.apply_settings()
    yield 700
    check("options hide them again", not doubles(), doubles())

    Gui.activateWorkbench("PartDesignWorkbench")
    yield 1000
    check("toolbars as before", bars() == before, bars())
    check("panel list as before", floating.GetString("Widgets") == list_before)
    check("panel place as before", mw.dockWidgetArea(dock("Tasks")) == area)
    check("width as before", abs(left() - width) < 3, (width, left()))
    check("corner as before", mw.corner(Qt.BottomLeftCorner) == corner)
    check("stored toolbars as before", all(stored().get(k) == v for k, v in saved.items()))

    # Closing FreeCAD during a session: everything is back before it saves.
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 1000
    for name in list(App.listDocuments()):
        App.closeDocument(name)
    mw.mainWindowClosed.emit()
    check("back before closing", floating.GetString("Widgets") == list_before and "View" in bars()
          or not mw.isVisible(), bars())


def claude_steps():
    """The way of the Claude app: its server script, the port, and the tools."""
    import json
    import socket
    import subprocess
    import threading

    from freecad.FeatureFlow import claude_link, claude_tools, controller, settings

    Gui.getMainWindow().resize(1500, 900)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    link, button = c.claude, c.ribbon.claude
    opened, asked = [], []
    claude_link.open_app = lambda: opened.append("app")
    claude_link.install = lambda: opened.append("install")
    file = claude_link.connection_file()
    check("off at first", not link.is_on() and not button.isChecked() and not os.path.exists(file))
    welcome = claude_link.welcome

    def decline():
        box = QtWidgets.QApplication.activeModalWidget()
        box.grab().save(os.path.join(OUT, "claude_welcome.png"))
        box.reject()

    QtCore.QTimer.singleShot(700, decline)
    check("closing the question means no", not welcome())
    claude_link.welcome = lambda: asked.append(1)
    button.click()
    check("no without consent", asked and not link.is_on() and not button.isChecked())
    claude_link.welcome = lambda: True
    button.click()
    check("on after consent", link.is_on() and button.isChecked() and opened == ["install"], opened)
    check("only this user reads the secret", os.stat(file).st_mode & 0o777 == 0o600)
    check("only this computer", link._server.serverAddress().toString() == "127.0.0.1")
    c.ribbon.grab().save(os.path.join(OUT, "claude_on.png"))

    folder = os.path.join(OUT, "extension")
    os.makedirs(folder, exist_ok=True)
    for name, data in claude_link._contents().items():
        with open(os.path.join(folder, name), "wb") as target:
            target.write(data)
    with open(os.path.join(folder, "manifest.json")) as source:
        how = json.load(source)["server"]["mcp_config"]
    check("Python for the Claude app exists", os.path.exists(how["command"]), how["command"])
    os.environ["APPIMAGE"] = "x"
    check("Linux packages use the system's Python", claude_link.python() == "python3")
    del os.environ["APPIMAGE"]
    server = subprocess.Popen(
        [how["command"], *(a.replace("${__dirname}", folder) for a in how["args"])],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, env={}, cwd="/")
    inbox = []
    threading.Thread(target=lambda: [inbox.append(json.loads(l)) for l in server.stdout],
                     daemon=True).start()
    number = [0]

    def send(method, **params):
        number[0] += 1
        server.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number[0], "method": method,
                                       "params": params}).encode() + b"\n")
        server.stdin.flush()

    def wait():  # FreeCAD answers in its event loop, so the test must not block it
        for _i in range(400):
            if inbox and inbox[-1]["id"] == number[0]:
                return
            yield 25

    result = lambda: inbox[-1].get("result", inbox[-1])
    text = lambda: result()["content"][0].get("text", "")
    good = lambda: not result().get("isError") and "error" not in inbox[-1]
    data = lambda: json.loads(text()) if good() else {}

    def tool(called, /, **arguments):
        send("tools/call", name=called, arguments=arguments)
        yield from wait()

    send("initialize", protocolVersion="2025-06-18", capabilities={})
    yield from wait()
    check("server introduces itself", result().get("protocolVersion") == "2025-06-18", result())
    send("tools/list")
    yield from wait()
    listed = {t["name"]: t for t in result()["tools"]}
    check("each tool is described", set(listed) == set(claude_tools.TOOLS),
          set(listed) ^ set(claude_tools.TOOLS))
    import inspect
    for name, function in claude_tools.TOOLS.items():
        given = set(inspect.signature(function).parameters)
        check(f"inputs of {name}", given == set(listed[name]["inputSchema"]["properties"]), given)
    send("nonsense")
    yield from wait()
    check("unknown method", inbox[-1].get("error", {}).get("code") == -32601)

    yield from tool("get_model")
    check("no document", good() and data()["document"] is None, text())
    yield from tool("create_sketch", on="XY", geometry=[])
    check("explains the missing document", not good() and "new_document" in text(), text())
    yield from tool("new_document", name="Bracket")
    check("document", good() and App.ActiveDocument.Label == "Bracket", text())
    doc = App.ActiveDocument
    # The request "a plate 80 x 50 with two holes"
    yield from tool("create_sketch", on="XY", label="Plate sketch", geometry=[
        {"type": "rectangle", "id": "plate", "corner": [-38, -22], "width": 70, "height": 40},
        {"type": "line", "id": "d", "from": [-38, -22], "to": [32, 18], "construction": True}],
        relations=[{"type": "coincident", "entities": ["d.start", "plate.bottom.start"]},
                   {"type": "coincident", "entities": ["d.end", "plate.top.start"]},
                   {"type": "midpoint", "entities": ["origin", "d"]}],
        dimensions=[{"type": "distance", "entities": ["plate.bottom"], "value": 80, "name": "width"},
                    {"type": "distance", "entities": ["plate.right"], "value": 50}])
    check("sketch fully defined", good() and data()["sketch"].get("degrees_of_freedom") == 0, text())
    sketch = data().get("name")
    yield from tool("create_feature", type="extrude_boss", sketch=sketch, length=8, label="Plate")
    pad = data().get("name")
    check("plate", good() and abs(data()["size"]["volume"] - 32000) < 1, text())
    yield from tool("inspect_object", name="Plate")
    top = [n for n, f in data().get("faces", {}).items() if f.get("normal") == [0, 0, 1]]
    check("top face found", len(top) == 1, text()[:600])
    yield from tool("create_sketch", on={"object": pad, "face": top[0]}, geometry=[
        {"type": "circle", "id": "a", "center": [-25, 0], "radius": 3},
        {"type": "circle", "id": "b", "center": [25, 0], "radius": 4}],
        relations=[{"type": "equal", "entities": ["a", "b"]},
                   {"type": "horizontal", "entities": ["a.center", "b.center"]}],
        dimensions=[{"type": "diameter", "entities": ["a"], "value": 6.6}])
    check("hole sketch", good() and data()["sketch"]["origin"][2] == 8, text())
    holes = data().get("name")
    yield from tool("create_feature", type="extrude_cut", sketch=holes, through_all=True)
    cut = data().get("name")
    check("two holes", good() and abs(data()["size"]["volume"] - (32000 - 2 * 3.3 ** 2 * 3.14159265 * 8)) < 1,
          text())
    yield from tool("inspect_object", name=cut)
    upright = [n for n, e in data().get("edges", {}).items() if e["kind"] == "line"
               and abs(e["length"] - 8) < 1e-6 and abs(e["from"][0]) > 39]
    check("four corners", len(upright) == 4, upright)
    yield from tool("create_feature", type="fillet", edges=upright, size=5)
    check("rounded", good(), text())
    fillet = data().get("name")
    yield from tool("edit_sketch", sketch=sketch, set_dimensions={"width": 100})
    check("wider", good() and abs(doc.getObject(fillet).Shape.BoundBox.XLength - 100) < 1e-6, text())
    yield from tool("set_values", object=pad, values={"Length": 10})
    check("thicker", good() and abs(doc.getObject(fillet).Shape.BoundBox.ZLength - 10) < 1e-6, text())
    count = len(doc.Objects)

    # What must fail, and leave nothing behind
    bad = {
        "unknown object": ("inspect_object", {"name": "Nothing"}),
        "unknown tool": ("format_disk", {}),
        "wrong argument": ("undo", {"foo": 1}),
        "wrong type": ("create_feature", {"type": "extrude_boss", "sketch": sketch, "length": "long"}),
        "too large a radius": ("create_feature", {"type": "fillet", "edges": ["Edge1"], "size": 500}),
        "no such edge": ("create_feature", {"type": "fillet", "edges": ["Edge999"], "size": 1}),
        "round face": ("create_sketch", {"on": {"object": "Body", "face": "Face99"}, "geometry": []}),
        "contradiction": ("edit_sketch", {"sketch": sketch, "dimensions": [
            {"type": "distance", "entities": ["g0"], "value": 55}]}),
        "relation that does not fit": ("edit_sketch", {"sketch": holes, "relations": [
            {"type": "parallel", "entities": ["g0", "g1"]}]}),
        "unknown entity": ("edit_sketch", {"sketch": holes, "relations": [
            {"type": "equal", "entities": ["g0", "g77"]}]}),
        "unknown property": ("set_values", {"object": pad, "values": {"Foo": 1}}),
        "impossible value": ("set_values", {"object": pad, "values": {"Length": 0}}),
        "needed object": ("delete_objects", {"names": [sketch]}),
        "Python without leave": ("run_python", {"code": "import os; os.x = 1"}),
    }
    volume = doc.getObject(fillet).Shape.Volume
    inside = [o.Name for o in doc.getObject("Body").Group]
    for title, (name, arguments) in bad.items():
        yield from tool(name, **arguments)
        same = (len(doc.Objects) == count
                and [o.Name for o in doc.getObject("Body").Group] == inside and all(o.isValid() for o in doc.Objects)
                and abs(doc.getObject(fillet).Shape.Volume - volume) < 1e-6)
        check(f"refused: {title}", not good() and same, text())
    check("no code ran", not hasattr(os, "x"))

    yield from tool("take_picture", view="isometric")
    check("picture", good() and result()["content"][0]["type"] == "image", str(result())[:200])
    if good():
        import base64
        with open(os.path.join(OUT, "claude_view.png"), "wb") as target:
            target.write(base64.b64decode(result()["content"][0]["data"]))
    view = Gui.ActiveDocument.ActiveView
    middle = view.getPointOnViewport(V(0, 0, 5))
    check("the user sees the part", all(0 < a < b for a, b in zip(middle, view.getSize())), middle)
    model = Gui.getMainWindow().findChild(QtWidgets.QDockWidget, "Model")
    check("model tree in front", not model.visibleRegion().isEmpty())
    full_shot("claude_part")

    yield from tool("undo", steps=2)
    check("undo", good() and abs(doc.getObject(fillet).Shape.BoundBox.XLength - 80) < 1e-6, text())
    doc.openTransaction("By hand")
    doc.addObject("App::DocumentObjectGroup", "Mine")
    doc.commitTransaction()
    yield from tool("undo")
    check("user's steps stay", not good() and doc.getObject("Mine") is not None, text())
    doc.undo()

    Gui.ActiveDocument.setEdit(doc.getObject(pad))
    yield 500
    yield from tool("set_values", object=pad, values={"Length": 12})
    check("waits while the user edits", not good() and "editing" in text(), text())
    yield from tool("get_model")
    check("sees that the user edits", good() and data()["user_is_editing"] == pad, text())
    Gui.Control.closeDialog()
    Gui.ActiveDocument.resetEdit()
    yield 400

    yield from tool("delete_objects", names=[fillet])
    check("last feature deleted", good() and doc.getObject(fillet) is None
          and doc.getObject("Body").Tip.Name == cut, text())
    yield from tool("undo")
    check("and back", good() and doc.getObject("Body").Tip.Name == fillet
          and [o.Name for o in doc.getObject("Body").Group] == inside, text())

    # The other features, on a turned and hollowed part
    yield from tool("create_body", label="Pin")
    pin = data().get("name")
    yield from tool("create_sketch", on="XZ", body=pin, geometry=[
        {"type": "polygon", "id": "p", "points": [[0, 0], [3.3, 0], [3.3, 20], [0, 20]]}])
    check("polygon", good(), text())
    yield from tool("create_feature", type="revolve_boss", sketch=data().get("name"), axis="sketch_y")
    check("turned pin", good() and abs(data()["size"]["volume"] - 3.3 ** 2 * 3.14159265 * 20) < 1, text())
    yield from tool("create_body", label="Box")
    box = data().get("name")
    yield from tool("create_sketch", on="XY", body=box, geometry=[
        {"type": "rectangle", "id": "r", "corner": [0, 0], "width": 60, "height": 40}])
    yield from tool("create_feature", type="extrude_boss", sketch=data().get("name"), length=20)
    solid = data().get("name")
    yield from tool("create_sketch", on={"object": solid, "face": "Face6"}, body=box, geometry=[
        {"type": "circle", "id": "h", "center": [8, 8], "radius": 2}])
    yield from tool("create_feature", type="extrude_cut", sketch=data().get("name"), length=5, body=box)
    one = data().get("name")
    removed = lambda: 48000 - data()["size"]["volume"]
    single = 3.14159265 * 4 * 5
    check("one hole", good() and abs(removed() - single) < .1, text())
    yield from tool("create_feature", type="linear_pattern", features=[one], axis="x", spacing=12,
                    count=4, body=box)
    check("row of holes", good() and abs(removed() - 4 * single) < .1, text())
    yield from tool("create_feature", type="chamfer", edges=["Edge1"], size=1, body=box)
    check("chamfer", good(), text())
    yield from tool("create_body", label="Hollow")
    hollow = data().get("name")
    yield from tool("create_sketch", on="XY", body=hollow, geometry=[
        {"type": "rectangle", "id": "r", "corner": [0, 0], "width": 30, "height": 30}])
    yield from tool("create_feature", type="extrude_boss", sketch=data().get("name"), length=10)
    yield from tool("create_feature", type="shell", faces=["Face6"], size=2, body=hollow)
    check("shell keeps the outer size", good() and abs(data()["size"]["volume"] - (9000 - 26 * 26 * 8)) < 1,
          text())
    yield from tool("create_sketch", on="XY", body=box, geometry=[
        {"type": "circle", "id": "h", "center": [40, 20], "radius": 1}])
    yield from tool("create_feature", type="extrude_cut", sketch=data().get("name"), through_all=True)
    check("cut from below", good() or "reversed" in text(), text())
    if not good():
        yield from tool("create_feature", type="extrude_cut", sketch=[
            o.Name for o in doc.Objects if o.isDerivedFrom("Sketcher::SketchObject")][-1],
            through_all=True, reversed=True)
        check("cut the other way", good(), text())
    drilled = data().get("name")
    volume = data()["size"]["volume"]
    yield from tool("create_feature", type="mirror", features=[drilled], plane="XZ", body=box)
    check("mirror outside is refused", not good(), text())
    yield from tool("create_feature", type="circular_pattern", features=[drilled], axis="z",
                    count=3, angle=20, body=box)
    check("circular pattern", good() and abs(volume - data()["size"]["volume"] - 2 * 3.14159265 * 20)
          < .1, text())

    # Assembly: the pin into the hole of the plate
    yield from tool("create_assembly", parts=["Body", pin])
    check("assembly", good() and len(data()["components"]) == 2, text())
    assembly, (plate, bolt) = data().get("name"), list(data().get("components", {"": 0, " ": 0}))
    yield from tool("inspect_object", name=plate)
    bores = [n for n, f in data().get("faces", {}).items() if f["kind"] == "cylinder"
             and abs(f["radius"] - 3.3) < 1e-6]
    top = [n for n, f in data().get("faces", {}).items() if f.get("normal") == [0, 0, 1]]
    yield from tool("inspect_object", name=bolt)
    shaft = [n for n, f in data().get("faces", {}).items() if f["kind"] == "cylinder"]
    ends = [n for n, f in data().get("faces", {}).items() if f["kind"] == "plane"]
    check("elements found", len(bores) == 2 and len(shaft) == 1 and len(ends) == 2, (bores, shaft, ends))
    yield from tool("add_mate", assembly=assembly, type="concentric", entities=[
        {"component": plate, "element": bores[0]}, {"component": bolt, "element": shaft[0]}])
    check("concentric mate", good(), text())
    axis = doc.getObject(plate).Shape.getElement(bores[0]).Surface
    turned = doc.getObject(bolt).Shape.getElement(shaft[0]).Surface
    gap = (turned.Center - axis.Center).cross(axis.Axis).Length
    check("pin sits in the hole", gap < 1e-4, gap)
    yield from tool("add_mate", assembly=assembly, type="angle", value=5, entities=[
        {"component": plate, "element": bores[0]}, {"component": bolt, "element": shaft[0]}])
    check("mate that does not fit", not good(), text())
    yield from tool("add_mate", assembly=assembly, type="distance", entities=[
        {"component": plate, "element": top[0]}, {"component": bolt, "element": ends[0]}])
    check("distance needs a value", not good() and "value" in text(), text())
    before = doc.getObject(bolt).Placement.copy()
    yield from tool("add_mate", assembly=assembly, type="coincident", entities=[
        {"component": plate, "element": top[0]}, {"component": bolt, "element": ends[0]}])
    check("coincident mate", good(), text())
    yield from tool("undo")
    check("mate undone", good() and doc.getObject(bolt).Placement.isSame(before, 1e-4), text())
    full_shot("claude_assembly")
    Gui.ActiveDocument.resetEdit()
    yield 400

    claude_link.confirm_python = lambda: True
    button._allow_python(True)
    yield from tool("run_python", code="print(len(doc.Objects) > 5)")
    check("Python with leave", good() and text().strip() == "True", text())
    count = len(doc.Objects)
    yield from tool("run_python", code="doc.addObject('Part::Box', 'X'); 1 / 0")
    check("failed Python leaves nothing", not good() and "ZeroDivision" in text()
          and len(doc.Objects) == count, text())
    button._allow_python(False)
    yield from tool("run_python", code="print(1)")
    check("Python off again", not good(), text())

    # A stranger on this computer without the secret
    with open(file) as source:
        port = json.load(source)["port"]

    def knock(message):
        answer = []

        def talk():
            with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
                try:
                    s.sendall(message)
                    answer.append(s.recv(1000))
                except OSError:
                    answer.append(b"")

        threading.Thread(target=talk, daemon=True).start()
        for _i in range(100):
            if answer:
                break
            yield 25
        return answer[0] if answer else None

    objects = len(doc.Objects)
    for title, message in {
        "wrong secret": json.dumps({"token": "x", "tool": "undo", "arguments": {}}).encode() + b"\n",
        "no secret": b'{"tool": "undo", "arguments": {}}\n',
        "web page": b"POST / HTTP/1.1\r\nHost: localhost\r\n\r\n{}\n",
        "garbage": b"\xff\x00[]\n",
    }.items():
        answer = yield from knock(message)
        check(f"stranger gets nothing: {title}", answer == b"", answer)
    check("nothing happened", len(doc.Objects) == objects)

    button.click()
    check("off again", not link.is_on() and not button.isChecked() and not os.path.exists(file))
    yield from tool("get_model")
    check("clear message when off", not good() and "Claude button" in text(), text())
    settings.put("ClaudeReady", True)
    button.click()
    check("on again", link.is_on())
    yield from tool("get_model")
    check("same server works again", good(), text())
    Gui.activateWorkbench("PartDesignWorkbench")
    yield 1000
    check("off after leaving FeatureFlow", not link.is_on() and not os.path.exists(file))
    server.stdin.close()
    server.wait(5)
    check("server ends with the app", server.returncode == 0, server.returncode)


def drawing_steps():
    """Sheet, dimensions by selection and from the model, parts list."""
    from freecad.FeatureFlow import catalog, centers, controller, drawdims, drawing

    mw = Gui.getMainWindow()
    mw.resize(1500, 900)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    bar = c.relation_bar
    said = []
    drawing.message = lambda text, *_a: said.append(text)
    C = Sketcher.Constraint

    def page():
        return drawing.active_page()

    def dims():
        return {d.Name: d for d in drawdims.dimensions(page())}

    def values(kind):
        return sorted(round(d.getRawValue(), 3) for d in dims().values() if d.Type == kind)

    def settle():
        for _i in range(6):
            yield 400
            c.keeper.tick(False)

    def item(direction):
        return next(v for v in drawing.all_views(page())
                    if (v.Direction - V(*direction)).Length < 1e-6)

    Gui.runCommand("FeatureFlow_Drawing")
    check("no document, no error", App.ActiveDocument is None)
    doc = App.newDocument("Part")
    Gui.runCommand("FeatureFlow_Drawing")
    check("nothing to draw is said", len(said) == 1 and page() is None, said)
    Gui.runCommand("FeatureFlow_ModelItems")
    Gui.runCommand("FeatureFlow_PartsList")
    check("commands need a sheet", len(said) == 1, said)

    # an unsymmetrical bracket: slanted corner, two holes, one fillet
    body = doc.addObject("PartDesign::Body", "Body")
    body.Label = "Bracket"
    planes = {o.Name[:2]: o for o in body.Origin.OriginFeatures if "Plane" in o.Name}

    def sketch_on(support, name):
        sketch = body.newObject("Sketcher::SketchObject", name)
        sketch.AttachmentSupport = [support]
        sketch.MapMode = "FlatFace"
        return sketch

    base = sketch_on((planes["XY"], ""), "Base")
    points = [V(0, 0), V(80, 0), V(80, 30), V(60, 50), V(0, 50)]
    for i in range(5):
        base.addGeometry(Part.LineSegment(points[i], points[(i + 1) % 5]))
    for i in range(5):
        base.addConstraint(C("Coincident", i, 2, (i + 1) % 5, 1))
    for constraint in (C("Coincident", 0, 1, -1, 1), C("Horizontal", 0), C("Vertical", 1),
                       C("Horizontal", 3), C("Vertical", 4), C("DistanceX", 0, 1, 0, 2, 80),
                       C("DistanceY", 1, 1, 1, 2, 30), C("DistanceY", 4, 2, 4, 1, 50),
                       C("Angle", 1, 2, 2, 1, -2.356194490192345)):
        base.addConstraint(constraint)
    pad = body.newObject("PartDesign::Pad", "Pad")
    pad.Profile, pad.Length = base, 12
    doc.recompute()
    top = max(range(len(pad.Shape.Faces)), key=lambda i: pad.Shape.Faces[i].CenterOfMass.z) + 1
    holes = sketch_on((pad, f"Face{top}"), "Holes")
    for i, (x, y, d) in enumerate(((20, 20, 12), (50, 35, 8))):
        holes.addGeometry(Part.Circle(V(x, y, 0), V(0, 0, 1), d / 2))
        holes.addConstraint(C("DistanceX", -1, 1, i, 3, x))
        holes.addConstraint(C("DistanceY", -1, 1, i, 3, y))
        holes.addConstraint(C("Diameter", i, d))
    pocket = body.newObject("PartDesign::Pocket", "Pocket")
    pocket.Profile, pocket.Type = holes, 1
    doc.recompute()
    edge = next(i for i, e in enumerate(pocket.Shape.Edges, 1)
                if all(abs(v.X) < 1e-6 and abs(v.Y - 50) < 1e-6 for v in e.Vertexes))
    fillet = body.newObject("PartDesign::Fillet", "Fillet")
    fillet.Base, fillet.Radius = (pocket, [f"Edge{edge}"]), 5
    pocket.Visibility = base.Visibility = holes.Visibility = False
    doc.recompute()
    check("bracket is valid", body.Shape.isValid() and fillet.isValid()
          and abs(body.Shape.BoundBox.XMax - 80) < 1e-6, body.Shape.BoundBox)

    undo = doc.UndoCount
    Gui.runCommand("FeatureFlow_Drawing")
    yield 2500
    check("sheet opens", page() is not None and "Bracket" in page().Label)
    check("one undo step", doc.UndoCount == undo + 1, doc.UndoCount - undo)
    views = drawing.all_views(page())
    check("four views", len(views) == 4 and all(v.getVisibleEdges() for v in views))
    texts = page().Template.EditableTexts
    check("title and scale filled", "Bracket" in texts.values()
          and drawing.scale_text(page().Scale) in texts.values(), texts)
    check("no sample names", not {"A. Nemesis", "B. Hecate"} & set(texts.values()))

    def boxes():
        found = []
        for v in drawing.all_views(page()):
            parent = next((p for p in v.InList if p.isDerivedFrom("TechDraw::DrawProjGroup")), None)
            x = v.X.Value + (parent.X.Value if parent else 0)
            y = v.Y.Value + (parent.Y.Value if parent else 0)
            corners = v.getVisibleVertexes()
            half = [max(abs(p[i]) for p in corners) for i in (0, 1)]
            found.append((x - half[0], y - half[1], x + half[0], y + half[1]))
        return found

    def apart(found):
        free = all(a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1]
                   for i, a in enumerate(found) for b in found[:i])
        title = all(b[2] < page().PageWidth - drawing.TITLE[0] or b[1] > drawing.TITLE[1]
                    for b in found)
        inside = all(b[0] > 20 and b[1] > 10 and b[2] < page().PageWidth - 10
                     and b[3] < page().PageHeight - 10 for b in found)
        return free and title and inside

    check("views do not overlap", apart(boxes()), boxes())
    front, plan = item((0, -1, 0)), item((0, 0, 1))
    check("first angle: plan below", plan.Y.Value < front.Y.Value, page().ProjectionType)
    yield from settle()

    # dimensions from the model
    said.clear()
    Gui.runCommand("FeatureFlow_ModelItems")
    yield 600
    shot("drawing_items")
    check("lengths across", values("DistanceX") == [20, 50, 50, 80], values("DistanceX"))
    check("lengths up", values("DistanceY") == [12, 20, 30, 35], values("DistanceY"))
    check("holes", values("Diameter") == [8, 12], values("Diameter"))
    check("fillet", values("Radius") == [5], values("Radius"))
    check("angle", values("Angle") == [135], values("Angle"))
    check("all of them", said and said[-1].count(":") == 1, said)
    count = len(dims())
    Gui.runCommand("FeatureFlow_ModelItems")
    check("not twice", len(dims()) == count, said[-1])
    spots = [(_v.Name, round(d.X.Value), round(d.Y.Value)) for d in dims().values()
             for _v in [drawdims._references(d)[0]]]
    check("no two at one place", len(set(spots)) == len(spots), spots)

    # they follow the model, although FreeCAD numbers the edges anew
    def where():
        return {n: (round(d.X.Value, 1), round(d.Y.Value, 1)) for n, d in dims().items()}

    places = where()
    fixed = {n: (d.Type, drawdims._data(d)["refs"]) for n, d in dims().items()}
    names = {i: holes.Constraints[i].Type for i in range(holes.ConstraintCount)}
    doc.openTransaction("Change the model")
    body.removeObject(fillet)  # FreeCAD loses the edge of a fillet made by a script
    doc.removeObject("Fillet")
    body.Tip = pocket
    holes.setDatum(0, App.Units.Quantity("65 mm"))
    holes.setDatum(1, App.Units.Quantity("12 mm"))
    holes.setDatum(5, App.Units.Quantity("14 mm"))
    base.setDatum(next(i for i, x in enumerate(base.Constraints) if x.Type == "DistanceX"),
                  App.Units.Quantity("100 mm"))
    pad.Length = 25
    doc.recompute()
    doc.commitTransaction()
    yield from settle()
    shot("drawing_changed")
    check("across follows", values("DistanceX") == [50, 50, 65, 100], (values("DistanceX"), names))
    check("up follows", values("DistanceY") == [12, 25, 30, 35], values("DistanceY"))
    check("holes follow", values("Diameter") == [12, 14], values("Diameter"))
    check("same meaning as before",
          fixed == {n: (d.Type, drawdims._data(d)["refs"]) for n, d in dims().items()})
    for d in dims().values():
        if d.Type == "Diameter":
            anchor = drawdims._data(d)["refs"][0][1]
            want = holes.Geometry[anchor[1]].Radius * 2
            check(f"diameter at its hole {want:g}", abs(d.getRawValue() - want) < 1e-6)
    red = [d.Type for d in dims().values() if "color" in drawdims._data(d)]
    check("only the fillet's is red", red == ["Radius"], red)
    doc.undo()
    yield from settle()

    fillet = doc.Fillet
    check("dimensions are back in place", where() == places, (places, where()))
    check("undo brings all back", values("DistanceX") == [20, 50, 50, 80]
          and values("Radius") == [5]
          and not any("color" in drawdims._data(d) for d in dims().values()),
          values("DistanceX"))

    # center marks and center lines
    def marks():
        return {v.Name: centers.own_lines(v) for v in drawing.all_views(page())}

    before = {n: (d.Type, round(d.getRawValue(), 4)) for n, d in dims().items()}
    Gui.runCommand("FeatureFlow_CenterLines")
    yield 1200
    shot("drawing_centers")
    counts = [len(marks()[item(d).Name]) for d in ((0, -1, 0), (0, 0, 1), (-1, 0, 0))]
    check("crosses and axes", counts == [2, 4, 2], marks())
    check("none in the isometric view", sum(len(m) for m in marks().values()) == 8)
    cross = marks()[item((0, 0, 1)).Name]
    spots = {(round((a + c_) / 2, 2), round((b + d) / 2, 2)) for a, b, c_, d in cross}
    check("crosses sit on the holes", spots == {(-20, -5), (10, 10)}, spots)
    yield from settle()
    check("dimensions stay", before
          == {n: (d.Type, round(d.getRawValue(), 4)) for n, d in dims().items()})
    holes.setDatum(1, App.Units.Quantity("15 mm"))
    doc.recompute()
    yield from settle()
    yield 800
    spots = {round((b + d) / 2, 2) for _a, b, _c, d in marks()[item((0, 0, 1)).Name]}
    check("crosses follow", spots == {-10, 10}, spots)
    edges = item((0, 0, 1)).CosmeticEdges
    check("old crosses are gone", len(edges) == 4, len(edges))
    holes.setDatum(1, App.Units.Quantity("20 mm"))
    doc.recompute()
    yield from settle()
    Gui.runCommand("FeatureFlow_CenterLines")
    yield 800
    check("second click removes them", not any(marks().values())
          and not any(v.CosmeticEdges for v in drawing.all_views(page())), marks())
    yield from settle()

    # geometry that is gone, and back
    colors = {d.ViewObject.Color for d in dims().values()}
    pocket.Suppressed = fillet.Suppressed = True
    doc.recompute()
    yield from settle()
    red = [d for d in dims().values() if "color" in drawdims._data(d)]
    check("lost ones are red", len(red) == 7
          and all(d.ViewObject.Color[0] > .8 for d in red), len(red))
    pocket.Suppressed = fillet.Suppressed = False
    doc.recompute()
    yield from settle()
    check("usual color again", not any("color" in drawdims._data(d) for d in dims().values())
          and {d.ViewObject.Color for d in dims().values()} == colors,
          ({d.ViewObject.Color for d in dims().values()}, colors))

    # by selection
    for d in list(dims()):
        page().removeView(doc.getObject(d))
        doc.removeObject(d)
    doc.recompute()
    yield from settle()
    plan = item((0, 0, 1))

    def sight():
        return drawdims.Sight(plan)

    def line(slanted=False, level=False):
        for name, e in sight().edges:
            if e.Curve.TypeId == "Part::GeomLine":
                (ax, ay), (bx, by) = sight().ends(name)
                dx, dy = abs(ax - bx), abs(ay - by)
                if (slanted and dx > .1 and dy > .1) or (level and dy < 1e-6):
                    return name
        return None

    def pick(*names):
        Gui.Selection.clearSelection()
        for name in names:
            Gui.Selection.addSelection(doc.Name, plan.Name, name)
        bar.update_now()
        return list(bar.add_buttons) if bar.isVisible() else []

    rounds = {round(r, 3): (n, center) for n, center, r in sight().rounds()}
    big = max(r for r in rounds if r > 5)
    hole, hole2 = rounds[big][0], rounds[min(r for r in rounds if r != big and r != 3)][0]
    arc = next(n for n, e in sight().edges
               if e.Curve.TypeId == "Part::GeomCircle" and len(e.Vertexes) == 2)
    level = [n for n, e in sight().edges if e.Curve.TypeId == "Part::GeomLine"
             and abs(sight().ends(n)[0][1] - sight().ends(n)[1][1]) < 1e-6]
    upright = [n for n, e in sight().edges if e.Curve.TypeId == "Part::GeomLine"
               and abs(sight().ends(n)[0][0] - sight().ends(n)[1][0]) < 1e-6]
    tools = ["ordinate", "baseline"]
    cases = {
        "line": ([level[0]], ["length", *tools], "Distance"),
        "slanted line": ([line(slanted=True)], ["length", "horizontal", "vertical"], "Distance"),
        "circle": ([hole], ["diameter", "radius", *tools], "Diameter"),
        "arc": ([arc], ["radius", "diameter", *tools], "Radius"),
        "two holes": ([hole, hole2], ["distance", "horizontal", "vertical"], "Distance"),
        "parallel lines": (level[:2], ["distance"], "Distance"),
        "crossing lines": ([level[0], upright[0]], ["angle"], "Angle"),
        "line and hole": ([upright[0], hole], ["distance"], "Distance"),
        "three points": (["Vertex0", "Vertex1", "Vertex2"], ["angle3"], "Angle3Pt"),
    }
    for title, (names, keys, kind) in cases.items():
        shown = pick(*names)
        check(f"bar for {title}", shown == keys, (names, shown))
        if not shown:
            continue
        before = set(dims())
        bar.add_buttons[keys[0]].click()
        yield 300
        new = set(dims()) - before
        d = doc.getObject(new.pop()) if new else None
        check(f"dimension for {title}", d is not None and d.Type == kind
              and d.getRawValue() > .1, (d and d.getRawValue(), bar.message))
        check(f"listed for {title}", d is not None and len(bar.delete_buttons) >= 1)
    shot("drawing_bar")
    pick(hole)
    before = len(dims())
    bar.delete_buttons[0].click()
    yield 300
    check("delete in the bar", len(dims()) == before - 1)
    doc.undo()
    yield 300
    check("delete can be undone", len(dims()) == before)
    Gui.Selection.clearSelection()
    bar.update_now()
    check("bar hides", not bar.isVisible())

    # with the mouse, and FreeCAD's own tool
    view = drawing.page_widget()
    fits = view.transform().m11()
    fit = next(b for b in c.ribbon._head_buttons if b.command == "Std_ViewFitAll")
    check("fit button shows its name", fit.isVisible() and fit.text() == catalog.tr("Zoom to Fit"),
          fit.text())
    for title, act in (("button", fit.click), ("F key", lambda: QtTest.QTest.keyClick(view, Qt.Key_F))):
        view.scale(4, 4)
        view.setFocus()
        yield 200
        act()
        yield 300
        check(f"sheet fits again: {title}", abs(view.transform().m11() / fits - 1) < .05,
              (fits, view.transform().m11()))

    def spot(name):
        center = next(p for n, p, _r in sight().rounds() if n == name)
        radius = next(r for n, _p, r in sight().rounds() if n == name)
        scale = plan.getScale()
        parent = next(p for p in plan.InList if p.isDerivedFrom("TechDraw::DrawProjGroup"))
        x = parent.X.Value + plan.X.Value + (center[0] + radius * .7071) * scale
        y = parent.Y.Value + plan.Y.Value + (center[1] + radius * .7071) * scale
        return view.mapFromScene(QtCore.QPointF(x * 10, -y * 10))

    QtTest.QTest.mouseMove(view.viewport(), spot(hole))
    yield 100
    QtTest.QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, spot(hole))
    yield 500
    check("click on a circle opens the bar", bar.isVisible()
          and list(bar.add_buttons)[:2] == ["diameter", "radius"], Gui.Selection.getSelectionEx("", 0))
    shot("drawing_click")
    before = set(dims())
    bar.dismiss()
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, plan.Name, hole2)
    Gui.runCommand("TechDraw_DiameterDimension")
    yield 500
    if Gui.Control.activeDialog():
        Gui.Control.closeDialog()
    yield from settle()
    new = [dims()[n] for n in set(dims()) - before]
    check("FreeCAD's own dimension is kept too",
          len(new) == 1 and drawdims._data(new[0]) is not None, new)

    kept = len(dims())
    # Saved and opened again. FreeCAD itself crashes at closing while a dimension is
    # selected or the pointer is over a view.
    bar.dismiss()
    Gui.Selection.clearSelection()
    QtTest.QTest.mouseMove(view.viewport(), QtCore.QPoint(3, 3))
    yield 200
    QtCore.QCoreApplication.sendEvent(view.viewport(), QtCore.QEvent(QtCore.QEvent.Leave))
    yield 200
    path = os.path.join(OUT, "bracket.FCStd")
    doc.saveAs(path)
    App.closeDocument(doc.Name)
    yield 300
    doc = App.openDocument(path)
    sheet = next(o for o in doc.Objects if o.TypeId == "TechDraw::DrawPage")
    sheet.ViewObject.show()
    yield 2000
    yield from settle()
    check("same after opening", len(dims()) == kept
          and not any("color" in (drawdims._data(d) or {}) for d in dims().values()))
    diameters = values("Diameter")
    doc.Holes.setDatum(5, App.Units.Quantity("16 mm"))
    doc.recompute()
    yield from settle()
    check("follows after opening", 16 in values("Diameter"), (diameters, values("Diameter")))

    # A turned pin: 45 long as a sketch dimension and as a pocket's depth, one end with a
    # flat, and FreeCAD's preferences as it stores them itself, without arrowheads.
    prefs = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw")
    prefs.GetGroup("Dimensions").SetFloat("ArrowSize", .16)
    prefs.GetGroup("Labels").SetString("LabelFont", "")
    turned = App.newDocument("Turned")
    pin = turned.addObject("PartDesign::Body", "Pin")
    half = pin.newObject("Sketcher::SketchObject", "Half")
    half.AttachmentSupport = [([o for o in pin.Origin.OriginFeatures if "XZ" in o.Name][0], "")]
    half.MapMode = "FlatFace"
    points = [V(0, 0), V(15, 0), V(15, 40), V(9, 40), V(9, 45), V(15, 45), V(15, 90), V(0, 90)]
    for i in range(8):
        half.addGeometry(Part.LineSegment(points[i], points[(i + 1) % 8]))
    for i in range(8):
        half.addConstraint(C("Coincident", i, 2, (i + 1) % 8, 1))
        half.addConstraint(C("Vertical" if i % 2 else "Horizontal", i))
    half.addConstraint(C("Coincident", 0, 1, -1, 1))
    half.addConstraint(C("Distance", 5, 45))
    spin = pin.newObject("PartDesign::Revolution", "Revolution")
    spin.Profile, spin.ReferenceAxis = half, (half, ["V_Axis"])
    turned.recompute()
    flat = pin.newObject("Sketcher::SketchObject", "Flat")
    flat.AttachmentSupport = [([o for o in pin.Origin.OriginFeatures if "XY" in o.Name][0], "")]
    flat.MapMode = "FlatFace"
    flat.AttachmentOffset.Base = V(0, 0, 90)
    rectangle(flat, -20, 10, 40, 10)
    cut = pin.newObject("PartDesign::Pocket", "Pocket")
    cut.Profile, cut.Length = flat, 45
    half.Visibility = flat.Visibility = False
    turned.recompute()
    check("pin is valid", cut.isValid() and abs(pin.Shape.BoundBox.ZMax - 90) < 1e-3,
          pin.Shape.BoundBox)
    Gui.Selection.clearSelection()
    Gui.runCommand("FeatureFlow_Drawing")
    yield 2500
    Gui.runCommand("FeatureFlow_ModelItems")
    yield 600
    lengths = values("Distance") + values("DistanceY")
    check("the same length only once", lengths.count(45) == 1, lengths)
    Gui.runCommand("FeatureFlow_CenterLines")
    yield 1200
    shot("drawing_pin")
    axis = marks()[item((0, -1, 0)).Name]
    check("one axis through the whole pin", len(axis) == 1
          and max(axis[0][1], axis[0][3]) > 45 and min(axis[0][1], axis[0][3]) < -45, axis)
    check("arrowheads and font", all(d.ViewObject.Arrowsize.Value == 3.5
          and d.ViewObject.Font == "osifont" for d in dims().values()))
    old = next(iter(dims().values()))
    old.ViewObject.Arrowsize, old.ViewObject.Font = .16, ""
    c.keeper.page_shown()
    yield from settle()
    check("older dimensions are repaired", old.ViewObject.Arrowsize.Value == 3.5
          and old.ViewObject.Font == "osifont")
    sizes, labels = prefs.GetGroup("Dimensions"), prefs.GetGroup("Labels")
    check("FreeCAD's own defaults are back", sizes.GetFloat("ArrowSize", 3.5) == 3.5
          and labels.GetString("LabelFont", "osifont") == "osifont")
    lines = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/Standards")
    front = drawing.all_views(page())[0]

    def looks():
        stored = zipfile.ZipFile(io.BytesIO(bytes(
            front.dumpPropertyContent("CosmeticEdges", Compression=0))))
        numbers = re.findall(r'LineNumber value="(\d+)"', stored.read("Persistence.xml").decode())
        dim = drawdims.dimensions(page())[0].ViewObject
        return ([round(p.Value, 3) for p in (front.ViewObject.LineWidth, front.ViewObject.HiddenWidth,
                                             dim.LineWidth, dim.Fontsize, dim.Arrowsize)],
                set(numbers), lines.GetInt("LineStandard", -1))

    iso_look = ([.5, .25, .25, 3.5, 3.5], {"4"}, 2)
    check("new drawings follow DIN EN ISO", looks() == iso_look, looks())
    front.ViewObject.LineWidth, front.ViewObject.HiddenWidth = .7, .35
    own = drawdims.dimensions(page())[0].ViewObject
    own.LineWidth, own.Fontsize = .35, 5
    lines.SetInt("LineStandard", 1)
    count = len(front.CosmeticEdges)
    Gui.runCommand("FeatureFlow_DrawingStandard")
    yield 1000
    check("older drawings get DIN EN ISO", looks() == iso_look
          and len(front.CosmeticEdges) == count, (looks(), count, len(front.CosmeticEdges)))
    shot("drawing_iso")
    path = os.path.join(OUT, "turned.FCStd")
    turned.saveCopy(path)
    again = App.openDocument(path)
    [o for o in again.Objects if o.TypeId == "TechDraw::DrawPage"][0].ViewObject.show()
    yield 2500
    stored = [len(v.CosmeticEdges) for v in drawing.all_views(page())]
    Gui.runCommand("FeatureFlow_CenterLines")
    yield 1000
    left = [len(v.CosmeticEdges) for v in drawing.all_views(page())]
    check("center lines can go after opening the file again", sum(stored) > 3 and not any(left),
          (stored, left))
    again.saveCopy(path)  # nothing left to ask about
    App.closeDocument(again.Name)
    App.setActiveDocument(turned.Name)
    turned.getObject(front.findParentPage().Name).ViewObject.show()
    yield 800
    raw = turned.addObject("TechDraw::DrawViewDimension", "Raw")  # as FreeCAD's tools do
    check("also for FreeCAD's own dimensions", raw.ViewObject.Arrowsize.Value == 3.5
          and raw.ViewObject.Font == "osifont")
    turned.removeObject("Raw")
    sizes.SetFloat("ArrowSize", 2.5)
    labels.SetString("LabelFont", "Arial")
    c.keeper.page_shown()
    check("a chosen size and font stay", sizes.GetFloat("ArrowSize") == 2.5
          and labels.GetString("LabelFont") == "Arial")
    sizes.RemFloat("ArrowSize")
    labels.RemString("LabelFont")
    App.closeDocument(turned.Name)
    yield 300

    # third angle, large and long parts
    prefs = App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/General")
    for title, size, third in (("third angle", (80, 50, 12), True), ("house", (9000, 7000, 5000), False),
                               ("rod", (900, 10, 10), False), ("tower", (30, 30, 700), True),
                               ("bead", (3, 2, 2), False)):
        prefs.SetInt("ProjectionAngle", int(third))
        other = App.newDocument("Box")
        solid = other.addObject("Part::Box", "Box")
        solid.Length, solid.Width, solid.Height = size
        other.recompute()
        Gui.runCommand("FeatureFlow_Drawing")
        yield 2000
        check(f"{title} fits", apart(boxes()), (page().Scale, boxes()))
        check(f"{title}: plan on its side", (item((0, 0, 1)).Y.Value > 0) == third)
        said.clear()
        Gui.runCommand("FeatureFlow_ModelItems")
        check(f"{title}: no sketches is said", len(said) == 1, said)
        App.closeDocument(other.Name)
        yield 200
    prefs.RemInt("ProjectionAngle")

    # parts list
    doc = App.newDocument("Asm")
    sources = []
    for name, shape in (("Plate", Part.makeBox(80, 50, 12)), ("Pin", Part.makeCylinder(6, 40)),
                        ("Core", Part.makeBox(2, 2, 2))):
        feature = doc.addObject("Part::Feature", name)
        feature.Shape = shape
        feature.Visibility = False
        sources.append(feature)
    assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
    assembly.newObject("Assembly::JointGroup", "Joints")

    def place(source, *at):
        link = assembly.newObject("App::Link", source.Name + "Link")
        link.LinkedObject = source
        link.Label = source.Label
        link.Placement.Base = V(*at)
        return link

    place(sources[0], 0, 0, 0)
    place(sources[1], 20, 25, 12)
    place(sources[1], 60, 25, 12)
    place(sources[2], 40, 25, 5)  # hidden inside the plate
    doc.recompute()
    Gui.Selection.clearSelection()
    Gui.runCommand("FeatureFlow_Drawing")
    yield 2500
    check("assembly found by itself", page() is not None and apart(boxes()))
    undo = doc.UndoCount
    said.clear()
    Gui.runCommand("FeatureFlow_PartsList")
    yield 1000
    shot("drawing_parts")

    def balloons():
        return {getattr(v, drawing.PART_PROPERTY): v for v in page().Views
                if drawing.PART_PROPERTY in v.PropertiesList}

    def rows():
        sheet = drawing._table_view(page())[0].Source
        found, row = {}, 2
        while sheet.getContents(f"B{row}"):
            found[str(sheet.get(f"B{row}"))] = (str(sheet.get(f"A{row}")), str(sheet.get(f"C{row}")))
            row += 1
        return found

    check("parts list", {k: v[1] for k, v in rows().items()}
          == {"Plate": "1", "Pin": "2", "Core": "1"}, rows())
    check("balloons carry the item numbers", set(balloons()) == {"Plate", "Pin"}
          and all(b.Text == rows()[n][0] for n, b in balloons().items()),
          {n: b.Text for n, b in balloons().items()})
    check("the hidden part is named", said and "Core" in said[-1], said)
    check("parts list is one undo step", doc.UndoCount == undo + 1, doc.UndoCount - undo)
    clip = doc.addObject("Part::Feature", "Clip")
    clip.Shape = Part.makeBox(10, 10, 10)
    clip.Visibility = False
    place(clip, 35, 5, 12)
    place(sources[1], 75, 45, 12)
    doc.recompute()
    yield 800
    objects = len(page().Views)
    spots = {n: (b.X.Value, b.Y.Value) for n, b in balloons().items()}
    Gui.runCommand("FeatureFlow_PartsList")
    yield 1000
    shot("drawing_parts2")
    check("second click adds the new part", len(page().Views) == objects + 1
          and set(balloons()) == {"Plate", "Pin", "Clip"}, set(balloons()))
    check("quantities are new", rows()["Pin"][1] == "3" and rows()["Clip"][1] == "1", rows())
    check("old balloons stay in place", spots == {
        n: (b.X.Value, b.Y.Value) for n, b in balloons().items() if n in spots})
    sources[1].Label = "Bolt"
    for link in assembly.Group:
        if link.Label.startswith("Pin"):
            link.Label = link.Label.replace("Pin", "Bolt")
    doc.recompute()
    yield from settle()
    check("numbers stay until the next click", balloons()["Pin"].Text == rows()["Pin"][0],
          balloons()["Pin"].Text)
    Gui.runCommand("FeatureFlow_PartsList")
    yield 500
    check("a new name arrives", "Bolt" in rows() and balloons()["Pin"].Text == rows()["Bolt"][0],
          (rows(), {n: b.Text for n, b in balloons().items()}))
    c.keeper.stop()
    App.closeDocument(doc.Name)
    yield 300
    c.keeper.start()


def simulation_steps():
    """Study, supports and loads, calculation, colored result, optimized shape."""
    from freecad.FeatureFlow import controller, simulation, simview

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    doc = App.newDocument("Beam")
    body = doc.addObject("PartDesign::Body", "Body")
    box = body.newObject("PartDesign::AdditiveBox", "Box")
    box.Length, box.Width, box.Height = 100, 20, 20
    doc.recompute()
    c.ribbon.show_tab("simulation")
    yield 400
    panel = c.simulation()
    check("panel opens with the tab", panel.isVisible() and c.simulating())
    check("context", c.context() == "simulation", c.context())
    noicon = [b.command for b in c.ribbon.stack.currentWidget().findChildren(QtWidgets.QToolButton)
              if hasattr(b, "command") and b.icon().isNull()]
    check("icons", not noicon, noicon)
    check("offers the only part", panel.start_button.isEnabled())
    panel.start_button.click()
    yield 300
    study = simulation.study()
    check("study", study is not None and simulation.part(study) == body)
    check("needs a support", len(simulation.missing(study)) == 2, simulation.missing(study))
    check("cannot calculate yet", not panel.run_button.isEnabled())

    def face(x=None, z=None):
        for i, f in enumerate(body.Shape.Faces, 1):
            at = f.CenterOfMass
            if (x is not None and abs(at.x - x) < 1e-6) or (z is not None and abs(at.z - z) < 1e-6):
                return f"Face{i}"

    # the button first, then the face: the bar comes by itself
    panel.add("fixed")
    check("asks for a face", bool(panel._message))
    Gui.Selection.addSelection(doc.Name, "Body", "Box." + face(x=0))
    yield 300
    bar = c.relation_bar
    check("bar", bar.isVisible() and set(bar.add_buttons) == {
        "fixed", "slide", "force", "pressure", "keep"},
          list(bar.add_buttons))
    bar.add_buttons["fixed"].click()
    yield 300
    check("fixed", simulation.faces(simulation.conditions(study, "fixed")[0][0]) == [face(x=0)])
    check("bar shows it", len(bar.delete_buttons) == 1 and "fixed" not in bar.add_buttons)
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, "Body", "Box." + face(x=100))
    yield 300
    simulation._ask = lambda kind, start: 1000.
    bar.add_buttons["force"].click()
    yield 300
    force = simulation.conditions(study, "force")[0][0]
    check("force pushes onto the face", (force.DirectionVector - V(-1, 0, 0)).Length < 1e-6)
    simulation.set_direction(study, force, axis="z", flip=True)
    check("force downwards", (force.DirectionVector - V(0, 0, -1)).Length < 1e-6)
    doc.undo()
    check("undo", (simulation.direction(study, force) - V(-1, 0, 0)).Length < 1e-6)
    doc.redo()
    simulation.set_value(study, force, -500)
    check("negative turns it", simulation.value(force) == 500 and force.DirectionVector.z > .99)
    simulation.set_value(study, force, -1000)
    check("nothing missing", not simulation.missing(study), simulation.missing(study))
    Gui.Selection.clearSelection()
    panel.refresh()
    yield 300
    shot("setup")

    def finish():
        for _i in range(1000):
            if not panel.runner.running():
                break
            yield 100
        yield 100

    panel.run_button.click()
    check("runs beside FreeCAD", panel.runner.running(), panel._message)
    yield from finish()
    res = simulation.result(study)
    check("calculated", res is not None and not panel._message, panel._message)
    # beam theory with shear: F L3 / 3 E I + 1.2 F L / G A
    theory = 1000 * 100 ** 3 / (3 * 210000 * 20 ** 4 / 12) + 1.2 * 1000 * 100 / (80769 * 400)
    check("deflection as in the formula", abs(res.MaxMove / theory - 1) < .03,
          (res.MaxMove, theory))
    data = simulation.load(res)
    p, m = data["points"], data["mises"]
    at = (abs(p[:, 0] - 50) < 3) & (p[:, 2] > 19.99)
    stress = float((m[at] / (100 - p[at, 0]) * 50).mean())
    check("stress as in the formula", abs(stress / (1000 * 50 * 10 / (20 ** 4 / 12)) - 1) < .03,
          stress)
    check("safety", abs(simulation.safety(study, res) - 235 / res.MaxStress) < 1e-9)
    check("result is shown", panel.view.shown() and panel.view.legend.isVisible())
    switch = body.ViewObject.SwitchNode.whichChild
    check("part is covered, but not hidden in the document",
          switch.getValue() == -1 and body.ViewObject.Visibility)
    for field in simview.fields(data):
        panel.show_field(field)
        check("field " + field, panel.view.field == field and panel.view.shown())
    yield 200
    shot("result")
    panel._play()
    yield 300
    check("moves", panel.view.playing())
    panel._play()
    panel.toggle_result()
    check("part is back", not panel.view.shown() and switch.getValue() != -1)

    # pressure on the same face as a pull; a change makes the result old
    panel._later(lambda: simulation.delete(study, force))
    yield 300
    check("deleted", not simulation.conditions(study, "force"))
    pull = simulation.add(study, "pressure", [face(x=100)], 50)
    simulation.set_value(study, pull, -50)
    panel.refresh()
    check("old result is marked", simulation.outdated(study, res) and not panel.result_card.done)
    simulation.set_material(study, "6082")
    panel.run_button.click()
    yield from finish()
    res = simulation.result(study)
    data = simulation.load(res)
    end = data["move"][data["points"][:, 0] > 99.99][:, 0].mean()
    check("pull as in the formula", abs(end / (50 * 100 / 70000) - 1) < .02, end)
    check("aluminum weighs less", abs(simulation.mass(study, 1e6) - 2.7) < 1e-9)

    # cancel
    study_faces = set(simulation.faces(pull))
    panel.optimize_button.click()
    yield 1500
    folder = panel.runner._folder
    panel.stop_button.click()
    yield from finish()
    check("cancelled", not panel.runner.running() and not os.path.exists(folder), panel._message)
    check("no shape", simulation.shape_mesh(study) is None and study_faces)

    # a lighter shape for a load across
    simulation.delete(study, pull)
    force = simulation.add(study, "force", [face(x=100)], 1000)
    simulation.set_direction(study, force, axis="z", flip=True)
    simulation.set_option(study, simulation.FINE, "fast")
    simulation.set_option(study, simulation.SHARE, .5)
    simulation.apply(study, "keep", [face(z=20)])
    check("face to keep", simulation.kept_faces(study) == [face(z=20)])
    panel.refresh()
    panel.optimize_button.click()
    yield from finish()
    mesh = simulation.shape_mesh(study)
    check("optimized", mesh is not None and not panel._message, panel._message)
    share = mesh.Mesh.Volume / body.Shape.Volume
    check("half of the material", abs(share - .5) < .04, share)
    check("closed mesh", mesh.Mesh.isSolid() and not mesh.Mesh.hasNonManifolds())
    top = sum(f.Area for f in mesh.Mesh.Facets if all(abs(q[2] - 20) < 1e-3 for q in f.Points))
    check("kept face is whole", top > .97 * 2000, top)
    light = simulation.result(study, "shape")
    whole = simulation.result(study)
    page = panel._scroll.widget()
    check("panel shows everything", page.minimumSizeHint().width() <= panel._scroll.viewport().width()
          and panel.mapTo(mw, QtCore.QPoint(panel.width(), 0)).x() <= mw.width(),
          (page.minimumSizeHint().width(), panel.width()))
    check("checked", light is not None and light.MaxMove > whole.MaxMove,
          light and (light.MaxMove, whole.MaxMove))
    check("stiffer than by leaving out at random", light.MaxMove < 2.2 * whole.MaxMove)
    check("shape is shown", panel.view.shown() and panel.view.kind == "shape")
    shot("optimized")
    solid = simulation.make_solid(study)
    check("solid", solid.Shape.isValid() and len(solid.Shape.Solids) == 1
          and abs(solid.Shape.Volume / mesh.Mesh.Volume - 1) < .02, solid.Shape.Volume)

    # saved with the document
    path = os.path.join(OUT, "study.FCStd")
    doc.saveAs(path)
    App.closeDocument(doc.Name)
    yield 600
    check("nothing left of the closed document", not panel.view.shown())
    doc = App.openDocument(path)
    yield 600
    c.ribbon.show_tab("simulation")
    yield 300
    study = simulation.study()
    check("result still valid", not simulation.outdated(study, simulation.result(study)))
    panel.show_result("shape")
    check("shown after reopening", panel.view.shown())
    c.ribbon.show_tab("features")
    yield 200
    check("panel closes with its tab", not panel.isVisible() and not panel.view.shown())
    doc.getObject("Box").Length = 120
    doc.recompute()
    check("changed model is noticed", simulation.outdated(study, simulation.result(study)))
    c.ribbon.show_tab("simulation")
    Gui.activateWorkbench("PartDesignWorkbench")
    yield 500
    check("nothing stays outside FeatureFlow", not panel.isVisible())


def studies_steps():
    """An assembly with all kinds of study, compared with formulas."""
    from freecad.FeatureFlow import controller, simulation

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    doc = App.newDocument("Studies")
    assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
    links = []
    for i, name in enumerate(("Foot", "Arm")):
        part = doc.addObject("Part::Feature", name)
        part.Shape = Part.makeBox(50, 20, 20)
        part.Visibility = False
        link = assembly.newObject("App::Link", "Link" + name)
        link.LinkedObject, link.Label = part, name
        link.Placement = App.Placement(V(50 * i, 0, 0), App.Rotation())
        links.append(link)
    foot, arm = links
    doc.recompute()
    c.ribbon.show_tab("simulation")
    yield 300
    panel = c.simulation()
    panel.start_button.click()
    yield 200
    study = simulation.study()
    check("assembly", simulation.is_assembly(simulation.part(study))
          and len(simulation.members(study)) == 2)
    simulation.set_option(study, simulation.FINE, "fast")
    simulation.apply(study, "fixed", ["LinkFoot.Face1"])
    simulation.apply(study, "force", ["LinkArm.Face2"], 1000.)
    force = simulation.active(study, "force")[0][0]
    simulation.set_direction(study, force, axis="z", flip=True)

    def run(kind=None):
        if kind:
            panel.choose_study(kind)
        panel.refresh()
        panel.run_button.click()
        yield 100
        for _i in range(900):
            if not panel.runner.running():
                break
            yield 100
        yield 100

    def found():
        res = simulation.result(study, simulation.result_kind(study))
        return res, simulation.load(res) if res else {}

    def seen():
        """The result is on the screen without scrolling, even if the page is longer."""
        card, port = panel.result_card, panel._scroll.viewport()
        top = card.mapTo(port, QtCore.QPoint(0, 0)).y()
        return top >= 0 and top + card.height() <= port.height()

    def fits():
        page = panel._scroll.widget()
        return page.sizeHint().height() <= panel._scroll.viewport().height()

    yield from run()
    res, data = found()
    theory = 1000 * 100 ** 3 / (3 * 210000 * 20 ** 4 / 12) + 1.2 * 1000 * 100 / (80769 * 400)
    check("joined parts bend like one", res and abs(res.MaxMove / theory - 1) < .04,
          (res and res.MaxMove, theory, panel._message))
    check("both parts in the result", set(data["solid"]) == {0, 1})
    check("no optimizing of an assembly", panel.light_card.isHidden())
    static = res.MaxMove

    simulation.set_material(study, "6082", item=arm)
    check("own material", simulation.material(study, arm)["young"] == 70000
          and simulation.material(study, foot)["young"] == 210000)
    check("change is noticed", simulation.outdated(study, res))
    simulation.set_material(study, "s235")
    check("one material for all", simulation.material(study, arm)["young"] == 210000)

    yield from run("frequency")
    res, data = found()
    # Euler beam: 1.8751^2 / 2 pi * sqrt(E I / (rho A L^4)); shear lowers it a little
    theory = 1.8751 ** 2 / 2 / math.pi * math.sqrt(
        210e9 * .02 ** 4 / 12 / (7850 * .02 ** 2 * .1 ** 4))
    check("natural frequency", res and .9 < res.Frequencies[0] / theory < 1.01,
          (res and list(res.Frequencies), theory, panel._message))
    panel.show_mode(2)
    check("other shape", panel.view.shown() and panel.view.mode == 2)
    panel._play()
    yield 200
    check("swings", panel.view.playing())
    panel._play()

    yield from run("dynamic")
    res, data = found()
    check("sudden load is almost twice as bad", res and 1.8 < res.MaxMove / static < 2.05,
          (res and res.MaxMove, static, panel._message))
    check("time curve", panel.timeline.isVisible())
    yield 100
    check("result is in view with a time curve", seen())
    panel.show_moment(10)
    check("a moment", panel.view.moment == 10 and not panel.highest.isChecked())
    simulation.set_option(study, simulation.CURVE, "pulse")
    check("curve is noticed", simulation.outdated(study, res))
    panel._again()
    yield 100
    check("result is in view", seen())

    simulation.set_option(study, simulation.LARGE, True)
    yield from run("static")
    res, data = found()
    check("large deformation", res and abs(res.MaxMove / static - 1) < .02,
          (res and res.MaxMove, static, panel._message))
    simulation.set_option(study, simulation.LARGE, False)

    panel.choose_study("heat")
    check("heat needs something", bool(simulation.missing(study)))
    simulation.apply(study, "temperature", ["LinkFoot.Face1"], 20.)
    simulation.apply(study, "heat", ["LinkArm.Face2"], 40.)
    check("force counts for the stress from heat, too", len(simulation.active(study, "force")) == 1)
    yield from run()
    res, data = found()
    theory = 20 + 40 * .1 / (50 * .02 ** 2)  # P L / k A
    check("temperature", res and abs(res.MaxTemperature / theory - 1) < .01,
          (res and res.MaxTemperature, theory, panel._message))
    panel.show_field("temperature")
    check("temperature is shown", panel.view.field == "temperature" and panel.view.shown())
    final = res.MaxTemperature
    simulation.set_option(study, simulation.WARMING, True)
    simulation.set_option(study, simulation.WARM_TIME, 60.)
    yield from run()
    warm, data = found()
    check("still warming up", warm and 25 < warm.MaxTemperature < final,
          (warm and warm.MaxTemperature, panel._message))
    yield 100
    check("result is in view with heat", seen())

    panel.choose_study("static")
    arm.Placement.Base = V(60, 0, 0)
    doc.recompute()
    yield from run()
    check("names the loose part", "Arm" in panel._message, panel._message)
    check("no result pretends to be new", simulation.outdated(study, simulation.result(study)))


def flow_steps():
    """Wind tunnel: around a cube, and through a pipe with a bend."""
    from freecad.FeatureFlow import controller, flow, simulation, simview

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()

    def finish(panel):
        for _i in range(900):
            if not panel.runner.running():
                break
            yield 100
        yield 200

    doc = App.newDocument("Pipe")
    way = Part.Wire([Part.makeLine(V(0, 0, 0), V(0, 0, 60)),
                     Part.Arc(V(0, 0, 60), V(20 - 20 * math.cos(math.pi / 4), 0,
                                             60 + 20 * math.sin(math.pi / 4)), V(20, 0, 80)).toShape(),
                     Part.makeLine(V(20, 0, 80), V(60, 0, 80))])

    def tube(radius):
        start = Part.Wire(Part.makeCircle(radius, V(0, 0, 0), V(0, 0, 1)))
        return way.makePipeShell([start], True, True)

    pipe = doc.addObject("Part::Feature", "Pipe")
    pipe.Shape = tube(12).cut(tube(10))
    doc.recompute()
    Gui.runCommand("FeatureFlow_Sim_flow")
    c.ribbon.show_tab("simulation")
    yield 400
    panel = c.simulation()
    panel.wind_tunnel()
    yield 200
    study = simulation.study()
    check("the button makes a study", study is not None and simulation.study_kind(study) == "flow")
    check("only what a flow needs", not panel.fluid_card.isHidden() and panel.fixed_card.isHidden()
          and panel.material_card.isHidden() and panel.load_card.isHidden())
    check("around it nothing is missing", not simulation.missing(study))
    panel.inside_buttons[True].click()
    yield 200
    check("through it openings are missing", len(simulation.missing(study)) == 2)

    def ring(normal):
        return next(f"Face{i}" for i, f in enumerate(pipe.Shape.Faces, 1)
                    if isinstance(f.Surface, Part.Plane)
                    and (f.normalAt(0, 0) - normal).Length < 1e-6)

    panel.port_buttons[0].click()
    Gui.Selection.addSelection(doc.Name, "Pipe", ring(V(0, 0, -1)))
    yield 300
    bar = c.relation_bar
    check("bar offers inlet and outlet", set(bar.add_buttons) == {"inlet", "outlet"},
          list(bar.add_buttons))
    bar.add_buttons["inlet"].click()
    yield 300
    check("inlet", simulation.option(study, simulation.INLET) == [ring(V(0, 0, -1))])
    Gui.Selection.clearSelection()
    side = next(f"Face{i}" for i, f in enumerate(pipe.Shape.Faces, 1)
                if not isinstance(f.Surface, Part.Plane))
    check("a round face is no opening", bool(flow.open_faces(study, "outlet", [side])))
    flow.open_faces(study, "outlet", [ring(V(1, 0, 0))])
    check("nothing missing", not simulation.missing(study), simulation.missing(study))
    names = [simulation.option(study, w)[0] for w in (simulation.INLET, simulation.OUTLET)]
    inside = flow.room(study, [flow._cap(study, n) for n in names])
    length = 60 + 20 * math.pi / 2 + 40
    check("room inside", abs(inside.Volume / (math.pi * 100 * length) - 1) < .01, inside.Volume)
    try:
        flow.room(study, [flow._cap(study, names[0])])
        check("finds the open end", False)
    except flow.Unusable:
        check("finds the open end", True)
    simulation.set_option(study, simulation.FINE, "fast")
    simulation.set_option(study, simulation.FLUID, "water")
    simulation.set_option(study, simulation.RATE, 10.)
    simulation.set_option(study, simulation.BY_RATE, True)
    speed = 10 / 60000 / (math.pi * .01 ** 2)
    check("speed from the amount", abs(flow.speed(study) / speed - 1) < 1e-6)
    Gui.ActiveDocument.ActiveView.viewIsometric()
    Gui.SendMsgToActiveView("ViewFit")
    panel.refresh()
    check("amount without zeros", panel.rate_field.text() == "10 l/min", panel.rate_field.text())
    panel.rate_field.setValue(2.25)
    check("decimals stay", panel.rate_field.text().replace(",", ".") == "2.25 l/min"
          and panel.rate_field.value() == 2.25, panel.rate_field.text())
    panel.rate_field.setValue(10)
    yield 300
    shot("flow_setup")
    panel.run_button.click()
    check("runs", panel.runner.running(), panel._message)
    yield from finish(panel)
    res = simulation.result(study, "flow")
    check("calculated", res is not None and not panel._message, panel._message)
    # Blasius for the pipe, and 0.15 to 0.4 of the dynamic pressure for a bend this tight
    dynamic = 998.2 * speed ** 2 / 2
    turbulent = .3164 / (998.2 * speed * .02 / 1.002e-3) ** .25 * length / 20
    check("pressure loss as in tables", .8 * turbulent < res.PressureLoss / dynamic
          < 1.2 * turbulent + .5, (res.PressureLoss, res.PressureLoss / dynamic, turbulent))
    check("speed in the pipe", 1.1 * speed < res.MaxSpeed < 2 * speed, (res.MaxSpeed, speed))
    check("shown and moving", panel.view.shown() and panel.view.playing()
          and panel.view.legend.isVisible())
    yield 1500
    shot("flow_pipe")
    data = simulation.load(res)
    ends = data["paths"][range(len(data["paths"])), data["path_count"] - 1]
    check("paths reach the outlet", (ends[:, 0] > 55).mean() > .8, (ends[:, 0] > 55).mean())
    box = pipe.Shape.BoundBox
    check("paths stay in the pipe", data["paths"][..., 1].max() < box.YMax - 1.5)
    for field in ("slice", "pressure"):
        panel.show_field(field)
        yield 300
        check("shows " + field, panel.view.field == field)
        shot("flow_pipe_" + field)
    simulation.set_option(study, simulation.RATE, 12.)
    check("outdated after a change", simulation.outdated(study, res))
    App.closeDocument(doc.Name)
    yield 300

    doc = App.newDocument("Cube")
    cube = doc.addObject("Part::Box", "Cube")
    cube.Length = cube.Width = cube.Height = 100
    cube.Placement.Base = V(200, -30, 10)
    doc.recompute()
    yield 200
    panel.wind_tunnel()
    study = simulation.study()
    simulation.set_option(study, simulation.FINE, "fast")
    simulation.set_option(study, simulation.TOWARDS, "-y")
    panel.refresh()
    panel.run_button.click()
    yield from finish(panel)
    res = simulation.result(study, "flow")
    check("cube calculated", res is not None and not panel._message, panel._message)
    # a cube has a drag coefficient of 1.05
    check("drag of a cube", .8 < res.DragCoefficient < 1.3, res.DragCoefficient)
    check("area", abs(res.FrontArea / 1e4 - 1) < .01, res.FrontArea)
    check("pushed along the flow", res.FlowForce.y < 0 and abs(res.Drag + res.FlowForce.y) < 1e-6,
          res.FlowForce)
    data = simulation.load(res)
    front = data["points"][:, 1] > 69.9
    check("pressure in front", data["pressure"][front].max() > .7 * 60.2
          and data["pressure"][~front].min() < 0, data["pressure"][front].max())
    check("timeline", panel.timeline.isVisible())
    Gui.ActiveDocument.ActiveView.viewIsometric()
    Gui.SendMsgToActiveView("ViewFit")
    yield 1200
    shot("flow_cube")
    for field in simview.fields(data):
        panel.show_field(field)
        yield 300
        shot("flow_cube_" + field)
    panel.show_moment(10)
    check("stops at a moment", panel.view.moment == 10 and not panel.view.playing())
    panel.view.hide()
    check("part is back", cube.ViewObject.SwitchNode.whichChild.getValue() != -1)


def strength_steps():
    """Parts that only touch, and material that stays bent, compared with formulas."""
    from freecad.FeatureFlow import controller, femsetup, simulation

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()

    def run():
        panel.refresh()
        panel.run_button.click()
        yield 100
        for _i in range(2400):
            if not panel.runner.running():
                break
            yield 50
        yield 100

    def seen():
        """The result is on the screen without scrolling, even if the page is longer."""
        card, port = panel.result_card, panel._scroll.viewport()
        top = card.mapTo(port, QtCore.QPoint(0, 0)).y()
        return top >= 0 and top + card.height() <= port.height()

    def fits():
        page = panel._scroll.widget()
        return page.sizeHint().height() <= panel._scroll.viewport().height()

    doc = App.newDocument("Beams")
    assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
    for i, name in enumerate(("Lower", "Upper")):
        part = doc.addObject("Part::Feature", name + "Part")
        part.Shape, part.Visibility = Part.makeBox(100, 10, 5), False
        link = assembly.newObject("App::Link", name)
        link.LinkedObject, link.Placement.Base = part, V(0, 0, 5 * i)
    doc.recompute()
    c.ribbon.show_tab("simulation")
    yield 300
    panel = c.simulation()
    panel.start_button.click()
    yield 200
    study = simulation.study()
    simulation.set_option(study, simulation.FINE, "fast")
    simulation.apply(study, "fixed", ["Lower.Face1", "Upper.Face1"])
    simulation.apply(study, "force", ["Upper.Face2"], 100.)
    simulation.set_direction(study, simulation.active(study, "force")[0][0], axis="z", flip=True)
    one = 100 * 100 ** 3 / (3 * 210000 * 10 * 5 ** 3 / 12)  # a single beam
    yield from run()
    res = simulation.result(study)
    check("joined beams bend like one", res and abs(res.MaxMove / (one / 8) - 1) < .05,
          (res and res.MaxMove, one / 8, panel._message))
    panel.touch_all.setCurrentIndex(panel.touch_all.findData("friction"))
    panel.touch_all.activated.emit(panel.touch_all.currentIndex())
    yield 200
    check("contact is chosen", simulation.option(study, simulation.CONTACT)
          and simulation.outdated(study, res))
    panel.touch_open.click()
    yield 200
    check("touching parts are known", simulation.touching(study) == [("Lower", "Upper")]
          and len(panel.pair_rows) == 1 and "friction" in panel.pair_rows[0][2],
          simulation.touching(study))
    yield from run()
    res = simulation.result(study)
    check("loose beams slide on each other", res and abs(res.MaxMove / (one / 2) - 1) < .05,
          (res and res.MaxMove, one / 2, panel._message))
    yield 100
    check("result is in view with contact", seen())
    kinds = panel.pair_rows[0][1]
    kinds.setCurrentIndex(kinds.findData("bonded"))
    kinds.activated.emit(kinds.currentIndex())
    yield 200
    check("joined all the same",
          femsetup.rule(study, ("Lower", "Upper"))["kind"] == "bonded"
          and panel.touch_all.currentData() == "bonded", panel.touch_all.currentText())
    yield from run()
    res = simulation.result(study)
    check("they bend like one again", res and abs(res.MaxMove / (one / 8) - 1) < .05,
          (res and res.MaxMove, one / 8, panel._message))
    femsetup.set_rule(study, ("Lower", "Upper"), kind="friction")
    simulation.set_direction(study, simulation.active(study, "force")[0][0], flip=False)
    fixed = simulation.active(study, "fixed")[0][0]
    simulation._take_faces(study, fixed, ["Upper.Face1"])
    yield from run()
    check("names the part that lifts off", "Upper" in panel._message, panel._message)

    doc = App.newDocument("Bar")
    bar = doc.addObject("Part::Feature", "Bar")
    bar.Shape = Part.makeBox(60, 10, 10)
    doc.recompute()
    Gui.Selection.addSelection(bar)
    yield 200
    panel.start_button.click()
    yield 200
    study = simulation.study()
    simulation.set_option(study, simulation.FINE, "fast")
    simulation.apply(study, "fixed", ["Face1"])
    simulation.apply(study, "force", ["Face2"], 20000.)
    simulation.set_direction(study, simulation.active(study, "force")[0][0], axis="x", flip=False)
    panel.refresh()
    check("no contact for a single part", panel.touch_card.isHidden())
    panel.bent_box.click()
    yield 100
    yield from run()
    res = simulation.result(study)
    check("springs back below the yield strength", res and res.MaxStays < 1e-4,
          (res and (res.MaxPlastic, res.MaxStays), panel._message))
    force = simulation.active(study, "force")[0][0]
    simulation.set_value(study, force, 30000.)
    yield from run()
    res = simulation.result(study)
    (low, _zero), (high, end) = simulation._curve(simulation.material(study))
    stays = 60 * (300 - low) / (high - low) * end
    check("stays longer as in the formula", res and abs(res.MaxStays / stays - 1) < .05,
          (res and res.MaxStays, stays, panel._message))
    check("tells it", panel.tiles["plastic"].isVisible() and not panel.tiles["safety"].isVisible()
          and "mm" in panel.verdict.text(), panel.verdict.text())
    check("panel fits with the result", fits(), (panel._scroll.widget().sizeHint().height(),
                                                 panel._scroll.viewport().height()))
    shot("strength_bent")
    panel.show_field("plastic")
    check("shown in color", panel.view.shown() and panel.view.field == "plastic")
    panel.show_moment(len(panel.view.times()) - 1)
    check("without load at the end", panel.timeline._data[3].startswith("0 %"),
          panel.timeline._data[3])
    simulation.set_value(study, force, 60000.)
    yield from run()
    check("tells when it gives way", "%" in panel._message, panel._message)


def fem_steps():
    """Mesh quality, every support and load, contact rules, buckling, looking closer, and the
    way to FreeCAD's own FEM."""
    import numpy as np
    from freecad.FeatureFlow import catalog, controller, femreport, femsetup, simulation, simview

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()

    def wait():
        yield 100
        for _i in range(2400):
            if not panel.runner.running():
                break
            yield 50
        yield 100

    def run():
        panel.refresh()
        panel.run_button.click()
        yield from wait()

    def fits():
        page = panel._scroll.widget()
        return page.sizeHint().height() <= panel._scroll.viewport().height()

    def last(kind):
        return simulation.active(study, kind)[-1][0]

    doc = App.newDocument("Shaft")
    part = doc.addObject("Part::Feature", "Shaft")
    part.Shape = Part.makeCylinder(5, 100)
    doc.recompute()
    Gui.ActiveDocument.ActiveView.viewIsometric()
    Gui.SendMsgToActiveView("ViewFit")
    Gui.Selection.addSelection(part)
    c.ribbon.show_tab("simulation")
    yield 300
    panel = c.simulation()
    panel.start_button.click()
    yield 200
    study = simulation.study()
    side, top, bottom = (next(f"Face{i}" for i, f in enumerate(part.Shape.Faces, 1) if t(f)) for t in (
        lambda f: f.Surface.TypeId == "Part::GeomCylinder",
        lambda f: abs(f.CenterOfMass.z - 100) < 1e-6, lambda f: abs(f.CenterOfMass.z) < 1e-6))

    # Mesh
    panel.mesh_button.click()
    yield from wait()
    net = simulation.result(study, "net")
    check("mesh alone", net is not None and panel.view.shown() and panel.view.kind == "net"
          and panel.view.field == "rank", panel._message)
    data = simulation.load(net)
    check("quality told", femsetup.judge_mesh(data)[1] <= 1 and panel.mesh_text.text(),
          panel.mesh_text.text())
    check("no stresses for a mesh", panel.result_card.isHidden())
    check("panel fits with the mesh", fits())
    shot("fem_mesh")
    before = net.Elements
    panel.mesh_open.click()
    yield 100
    panel.size_field.setValue(4)
    panel.size_field.editingFinished.emit()
    yield 100
    check("own element size", femsetup.edge(study) == 4 and simulation.outdated(study, net))
    Gui.Selection.addSelection(part, top)
    panel.add("finer")
    yield 100
    femsetup.change_finer(study, 0, .8)
    panel.mesh_button.click()
    yield from wait()
    check("finer at a face", simulation.result(study, "net").Elements > 2 * before
          or simulation.result(study, "net").Elements > 3000,
          (before, simulation.result(study, "net").Elements))
    shot("fem_mesh_finer")
    femsetup.change_finer(study, 0)
    simulation.set_option(study, simulation.SIZE, 0.)
    panel.mesh_open.click()
    yield 100

    # Supports and loads
    simulation.set_option(study, simulation.FINE, "fast")
    check("bar offers what suits", set(simulation.applicable(study, [side])) >= {
        "round", "torque", "bearing"} and "round" not in simulation.applicable(study, [top]),
        (simulation.applicable(study, [side]), simulation.applicable(study, [top])))
    check("no bearing on a flat face", simulation.apply(study, "round", [top]) != "")
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(part, bottom)
    panel.add("fixed")
    Gui.Selection.addSelection(part, top)
    panel.add("torque")
    yield 100
    check("torque", abs(simulation.value(last("torque")) - 10) < 1e-6, panel._message)
    yield from run()
    res = simulation.result(study)
    stress = np.median(simulation.load(res)["mises"][
        np.abs(np.hypot(*simulation.load(res)["points"][:, :2].T) - 5) < 1e-3]) if res else 0
    wanted = 3 ** .5 * 10000 * 5 / (np.pi * 5 ** 4 / 2)
    check("stress of a twisted shaft", abs(stress / wanted - 1) < .05,
          (stress, wanted, panel._message))
    check("lists the forces of the supports", panel.detail_text.isVisible()
          and "Z -10 N m" in panel.detail_text.text(), panel.detail_text.text())
    check("panel fits with the result", fits(), (panel._scroll.widget().sizeHint().height(),
                                                 panel._scroll.viewport().height()))
    shot("fem_result")
    check("more fields", {"p1", "p3", "shear", "sx", "ux", "error"} <= set(
        simview.more_fields(panel.view.data())), simview.more_fields(panel.view.data()))
    for field in simview.more_fields(panel.view.data()):
        panel.show_field(field)
        check("field " + field, panel.view.field == field)
    panel.show_field("stress")
    panel.lines_button.click()
    panel.cut_button.click()
    yield 100
    check("section", panel.view.section and panel.view._second_faces.numVertices.getNum() > 10,
          panel.view.section)
    panel._cut(axis=2, share=.3)
    panel.show_field("sz")
    panel.show_field("stress")
    panel._cut(axis=0, share=.5)
    yield 200
    shot("fem_section")
    panel.cut_button.click()
    panel.probe_button.click()
    text = panel.view.value_at((0, -50, 50), (0, 50, 50))
    check("value at a place", text and "MPa" in text, text)
    panel.probe_button.click()
    panel.lines_button.click()
    page = femreport.page(study, res, panel.view)
    check("report", "<h1>Shaft</h1>" in page and "MPa" in page and page.count("<table>") >= 4)
    with open(os.path.join(OUT, "report.html"), "w", encoding="utf-8") as file:
        file.write(page)

    simulation.delete(study, last("torque"))
    for kind, face in (("remote", top), ("bearing", side), ("weight", None), ("spin", side)):
        simulation.apply(study, kind, [face] if face else [], simulation.START.get(kind))
        check("made: " + kind, [k for _o, k in simulation.active(study)][-1] == kind)
    panel.refresh()
    yield 100
    femsetup.set_data(study, last("remote"), fz=0., fx=100., pz=150.)
    check("numbers kept", femsetup.data(last("remote"))["fx"] == 100
          and abs(last("remote").ForceX.getValueAs("N") - 100) < 1e-6)
    check("weight needs no face", not simulation.missing(study), simulation.missing(study))
    shot("fem_loads")
    yield from run()
    res = simulation.result(study)
    check("all loads at once", res and not simulation.outdated(study, res), panel._message)
    sums = simulation.load(res)
    check("forces balance", np.abs(sums["reactions"][:, :3].sum(axis=0) + sums["force"]).max() < 1,
          (sums["reactions"], sums["force"]))
    for kind in ("remote", "bearing", "weight", "spin"):
        simulation.delete(study, last(kind))

    # Supports
    simulation.delete(study, last("fixed"))
    simulation.apply(study, "slide", [bottom])
    simulation.apply(study, "force", [top], 1000.)
    panel.refresh()
    yield from run()
    check("says what can still move", "Shaft" in panel._message, panel._message)
    simulation.apply(study, "round", [side])
    femsetup.set_data(study, last("round"), turn=True)
    simulation.apply(study, "elastic", [bottom], 1000.)
    simulation.apply(study, "shift", [top])
    femsetup.set_data(study, last("shift"), z=-.01)
    panel.refresh()
    yield 100
    shot("fem_supports")
    yield from run()
    res = simulation.result(study)
    check("supports of every kind", res and not simulation.outdated(study, res), panel._message)
    check("given movement", abs(simulation.load(res)["move"][:, 2].min() + .01) < 1e-4)
    for kind in ("round", "elastic", "shift"):
        if simulation.active(study, kind):
            simulation.delete(study, last(kind))

    # Buckling
    for obj, _kind in simulation.active(study):
        doc.removeObject(obj.Name)
    simulation.apply(study, "fixed", [bottom])
    simulation.apply(study, "force", [top], 1000.)
    panel.study_buttons["buckling"].click()
    yield 100
    yield from run()
    res = simulation.result(study, "buckling")
    euler = np.pi ** 2 * 210000 * np.pi * 5 ** 4 / 4 / 200 ** 2 / 1000
    check("buckling", res and abs(res.Factors[0] / euler - 1) < .03,
          (res and list(res.Factors), euler, panel._message))
    check("buckling is judged", "×" in panel.mode_tiles[0].value.text() and panel.verdict.text(),
          panel.verdict.text())
    shot("fem_buckling")

    # Refining
    panel.study_buttons["static"].click()
    panel.mesh_open.click()
    yield 50
    panel.refine_box.click()
    yield from run()
    res = simulation.result(study)
    rounds = simulation.load(res)["history"] if res else []
    check("refines", len(rounds) > 1 and len(simulation.load(res)["points"]) > 100, rounds)
    check("tells the rounds", "→" in panel.detail_text.text(), panel.detail_text.text())
    panel.refine_box.click()
    panel.mesh_open.click()

    # Heat
    panel.study_buttons["heat"].click()
    yield 100
    simulation.apply(study, "source", [side], 20.)
    simulation.apply(study, "radiation", [top], .9)
    panel.refresh()
    yield from run()
    res = simulation.result(study, "heat")
    check("heat source and radiation", res and res.MaxTemperature > 100,
          (res and res.MaxTemperature, panel._message))

    # Parts with a gap
    doc = App.newDocument("Gap")
    assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
    for i, name in enumerate(("Lower", "Upper")):
        one = doc.addObject("Part::Feature", name + "Part")
        one.Shape, one.Visibility = Part.makeBox(100, 10, 5), False
        link = assembly.newObject("App::Link", name)
        link.LinkedObject, link.Placement.Base = one, V(0, 0, 5.05 * i)
    doc.recompute()
    c.ribbon.show_tab("features")
    c.ribbon.show_tab("simulation")
    yield 300
    panel.start_button.click()
    yield 200
    study = simulation.study()
    simulation.set_option(study, simulation.FINE, "fast")
    simulation.apply(study, "fixed", ["Lower.Face1"])
    simulation.apply(study, "force", ["Upper.Face2"], 100.)
    simulation.set_direction(study, last("force"), axis="z", flip=True)
    yield from run()
    check("a gap is no joint", "Upper" in panel._message, panel._message)
    simulation.set_option(study, simulation.GAP, .1)
    check("the gap is found", [(p, round(g, 3)) for p, g in femsetup.near(study)] == [
        (("Lower", "Upper"), .05)], femsetup.near(study))
    simulation.apply(study, "fixed", ["Upper.Face1"])
    yield from run()
    res = simulation.result(study)
    one = 100 * 100 ** 3 / (3 * 210000 * 10 * 10 ** 3 / 12)
    check("joined over the gap", res and .95 < res.MaxMove / one < 1.1,
          (res and res.MaxMove, one, panel._message))
    panel.touch_open.click() if not panel._touch_open else None
    yield 100
    check("pair with its gap", len(panel.pair_rows) == 1)
    shot("fem_contact")
    femsetup.set_all(study, "slide")
    check("one kind for all", femsetup.rule(study, ("Lower", "Upper"))["kind"] == "slide")


def native_steps():
    """FreeCAD's own FEM: its tools in the ribbon, and the same answer from it."""
    import numpy as np
    from freecad.FeatureFlow import catalog, controller, femsetup, simulation

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    doc = App.newDocument("Shaft")
    part = doc.addObject("Part::Feature", "Shaft")
    part.Shape = Part.makeCylinder(5, 200)
    doc.recompute()
    Gui.ActiveDocument.ActiveView.viewIsometric()
    Gui.SendMsgToActiveView("ViewFit")
    Gui.Selection.addSelection(part)
    c.ribbon.show_tab("simulation")
    yield 300
    panel = c.simulation()
    panel.start_button.click()
    yield 200
    study = simulation.study()
    simulation.set_option(study, simulation.FINE, "fast")
    top, bottom = (next(f"Face{i}" for i, f in enumerate(part.Shape.Faces, 1)
                        if abs(f.CenterOfMass.z - z) < 1e-6) for z in (200, 0))
    simulation.apply(study, "fixed", [bottom])
    simulation.apply(study, "force", [top], 1000.)
    missing = [i[0] for k, _t, groups in catalog.TABS if k == "fem" for g in groups
               for item in g for i in (item, *(item[2] if len(item) > 2 else ()))
               if catalog.command(i[0]) is None]
    check("FreeCAD's FEM tools are all there", not missing, missing)
    c.ribbon.show_tab("fem")
    yield 300
    import FemGui
    check("they work on the study", FemGui.getActiveAnalysis() == study)
    check("the panel makes room", not panel.isVisible())
    shot("fem_tab")
    c.ribbon.show_tab("simulation")
    yield 200
    notes = femsetup.to_fem(study)
    yield 300
    solver = next(o for o in study.Group if o.isDerivedFrom("Fem::FemSolverObjectPython"))
    mesh = next(o for o in study.Group if o.isDerivedFrom("Fem::FemMeshShapeBaseObject"))
    check("opened in FreeCAD's FEM", Gui.activeWorkbench().name() == "FemWorkbench"
          and mesh.FemMesh.VolumeCount > 100 and not notes, (notes, mesh.FemMesh.VolumeCount))
    from femtools import ccxtools
    tools = ccxtools.FemToolsCcx(study, solver, test_mode=False)
    tools.update_objects()
    tools.setup_working_dir()
    tools.setup_ccx()
    said = tools.check_prerequisites()
    if not said:
        tools.purge_results()
        tools.write_inp_file()
        tools.ccx_run()
        tools.load_results()
    native = next((o for o in study.Group if o.isDerivedFrom("Fem::FemResultObject")), None)
    check("FreeCAD's FEM comes to the same", native and abs(
        max(native.DisplacementLengths) / (1000 * 200 / (210000 * np.pi * 25)) - 1) < .02,
        (said, native and max(native.DisplacementLengths)))
    shot("fem_native")
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 300

    # A mesh of FreeCAD's own calls its part "Shape". It is no part itself.
    import ObjectsFem
    from freecad.FeatureFlow import claude_tools, printing, robot, sheet
    doc = App.newDocument("Plate")
    plate = doc.addObject("Part::Box", "Plate")
    holder = doc.addObject("Part::Box", "Holder")
    mesh = ObjectsFem.makeMeshGmsh(doc)
    mesh.Shape = plate
    holder.Visibility = False
    doc.recompute()
    Gui.Selection.clearSelection()
    check("the mesh links to its part", mesh.Shape == plate, mesh.Shape)
    check("only the part can be calculated", simulation.candidates() == [plate],
          [o.Name for o in simulation.candidates()])
    check("only the part can be printed", [p.obj for p in printing.pieces()] == [plate])
    Gui.Selection.addSelection(mesh)
    check("a selected mesh is no part", simulation.candidates() == [plate] and sheet.sheet() is None)
    kept, robot.data = robot.data, lambda _obj: {"links": []}
    check("the robot sees only the part", [o for o, _s in robot.loose_parts(holder)] == [plate])
    robot.data = kept
    check("Claude can look at the mesh", "size" not in claude_tools.inspect_object(mesh.Name))
    for tab in ("simulation", "fem", "print", "robot", "simulation"):
        c.ribbon.show_tab(tab)
        yield 300
    check("the panel offers the part", panel.isVisible() and "Plate" in panel.start_text.text(),
          panel.start_text.text())


def example_steps():
    """Every example of FreeCAD's FEM: opens, each tab stands it, and it is calculated.

    EXAMPLES=1/3 takes the first of three parts, EXAMPLES=name a single one.
    """
    import importlib
    import pathlib
    import time

    import femexamples
    from femexamples import manager
    from freecad.FeatureFlow import controller, femfix, simulation

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    names = sorted(p.stem for p in pathlib.Path(femexamples.__file__).parent.glob("*.py")
                   if "def setup(" in p.read_text() and "def get_information" in p.read_text())
    which = os.environ.get("EXAMPLES", "1/1")
    names = [which] if which in names else names[int(which.split("/")[0]) - 1::int(which.split("/")[1])]
    raised = []
    hook, sys.excepthook = sys.excepthook, lambda *e: raised.append(
        "".join(traceback.format_exception(*e))[-700:])
    log = pathlib.Path(OUT, "freecad.log")

    def news(start):
        said = [x for x in log.read_text(errors="replace")[start:].split("\n")
                if re.search(r"Traceback|Error\b|Exception|rror:", x)
                # FreeCAD tries a quick way first, says this and goes on with the other one.
                and "femelements_count_ok" not in x]
        out = raised + said
        raised.clear()
        return out

    for name in names:
        begin, start = time.time(), log.stat().st_size
        print("....", name, file=LOG, flush=True)
        module = importlib.import_module("femexamples." + name)
        info = module.get_information()
        c.ribbon.show_tab("fem")
        yield 50
        try:
            doc = module.setup()
        except Exception:
            check(name + ": opens", False, traceback.format_exc()[-600:])
            continue
        doc.recompute()
        for tab in ("simulation", "fem", "print", "robot", "features", "assembly", "simulation"):
            c.ribbon.show_tab(tab)
            yield 60
        found = simulation.candidates()
        panel = c.simulation()
        said = news(start)
        check(name + ": every tab stands it", not said, said)
        if found and panel.start_button.isVisible() and panel.start_button.isEnabled():
            panel.start_button.click()
            yield 100
            study = simulation.study()
            check(name + ": a study of its own", study is not None, panel._message)
            for kind in ("frequency", "buckling", "dynamic", "heat", "flow", "static"):
                panel.choose_study(kind)
                yield 30
        said = news(start)
        check(name + ": the panel stands it", not said, said)
        c.ribbon.show_tab("fem")
        yield 50
        start = log.stat().st_size
        solver = next(o for o in doc.Analysis.Group
                      if o.isDerivedFrom("Fem::FemSolverObjectPython"))
        absent = femfix.missing(solver)
        try:  # just as the button "Run" of FreeCAD's list of examples does it
            manager.run_analysis(doc, name, run_solver=True)
        except Exception:
            raised.append(traceback.format_exc()[-600:])
        yield 50
        results = [o.Name for o in doc.Objects if o.isDerivedFrom("Fem::FemResultObject")
                   or o.isDerivedFrom("Fem::FemPostPipeline")]
        said = news(start)
        if absent:
            check(name + ": says that " + absent + " is missing", not results and not said
                  and femfix._box.isVisible() and not QtWidgets.QApplication.overrideCursor(),
                  (results, said))
            femfix._box.close()
        else:
            check(name + ": calculated", results and not said,
                  (info["solvers"], solver.Proxy.Type, results, said))
            pipes = [o for o in doc.Objects if o.isDerivedFrom("Fem::FemPostPipeline")]
            check(name + ": its result is in colour", all(
                o.ViewObject.Visibility and o.ViewObject.Field != "None" for o in pipes),
                [(o.ViewObject.Visibility, o.ViewObject.Field) for o in pipes])
        start = log.stat().st_size
        for tab in ("simulation", "print", "robot", "fem"):
            c.ribbon.show_tab(tab)
            yield 60
        said = news(start)
        check(name + ": the tabs stand its result", not said,
              said or "%.1f s" % (time.time() - begin))
        if os.environ.get("SHOTS"):
            Gui.ActiveDocument.ActiveView.viewIsometric()
            Gui.SendMsgToActiveView("ViewFit")
            yield 150
            shot("example_" + name)
        App.closeDocument(doc.Name)
        yield 30
    sys.excepthook = hook


def sheet_steps():
    """Sheet metal with the addon SheetMetal: tools, flat pattern against the formula, DXF."""
    from freecad.FeatureFlow import controller, ribbon, sheet

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    c.ribbon.show_tab("sheet")
    yield 500
    if not sheet.available():  # run without SHEETMETAL=<folder>
        page = c.ribbon.stack.currentWidget()
        offered = [b.command for b in page.findChildren(ribbon.CommandButton)
                   if b.command.startswith("FeatureFlow_Sheet_")]
        check("only offers to install the addon", offered == ["FeatureFlow_Sheet_install"], offered)
        shot("sheet_missing")
        return
    check("addon is there", sheet.available() and sheet.load())
    check("all tools", all(Gui.Command.get(t[2]) for t in sheet.TOOLS.values()),
          [t[2] for t in sheet.TOOLS.values() if not Gui.Command.get(t[2])])

    def accept():
        yield 300
        for _i in range(20):
            if Gui.Control.activeDialog():
                break
            yield 100
        shown = bool(Gui.Control.activeDialog())
        for _i in range(30):  # the button can come a little after the panel
            button = next((b for b in (box.button(QtWidgets.QDialogButtonBox.Ok) for box
                                       in mw.findChildren(QtWidgets.QDialogButtonBox))
                           if b and b.isVisible()), None)
            if button:
                button.click()
                break
            yield 100
        for _i in range(30):
            yield 100
            if not Gui.Control.activeDialog():
                break
        yield 300
        check("panel opened and closed", shown and not Gui.Control.activeDialog())

    doc = App.newDocument("Sheet")
    body = doc.addObject("PartDesign::Body", "Body")
    Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", body)
    sketch = body.newObject("Sketcher::SketchObject", "Outline")
    rectangle(sketch, 0, 0, 100, 60)
    doc.recompute()
    yield 200
    Gui.runCommand("FeatureFlow_Sheet_base")  # takes the unused sketch by itself
    yield from accept()
    base = body.Tip
    check("base flange", base and base.Shape.isValid() and abs(
        base.Shape.Volume - 6000 * base.Thickness.Value) < 1, base and base.Shape.Volume)
    t = base.Thickness.Value

    Gui.Selection.clearSelection()
    Gui.runCommand("FeatureFlow_Sheet_flange")
    yield 200
    check("asks for an edge", sheet.asker().waiting() and sheet.asker().hint.isVisible())
    top = max(e.CenterOfMass.z for e in base.Shape.Edges)
    edge = next(f"Edge{i}" for i, e in enumerate(base.Shape.Edges, 1)
                if abs(e.CenterOfMass.x - 100) < 1e-6 and abs(e.CenterOfMass.z - top) < 1e-6)
    Gui.Selection.addSelection(doc.Name, body.Name, base.Name + "." + edge)
    yield from accept()
    wall = body.Tip
    check("edge flange", wall != base and wall.Shape.isValid()
          and wall.Shape.BoundBox.ZLength > 5, wall.Name)
    check("no longer asking", not sheet.asker().waiting() and not sheet.asker().hint.isVisible())

    Gui.runCommand("FeatureFlow_Sheet_flat")
    yield 600
    flat = sheet.flat_of(body)
    check("flat pattern is shown", flat and flat.Visibility and not body.Visibility)
    if not flat:
        return
    length, width, thick = sheet.size(flat)
    r, k = wall.radius.Value, flat.KFactor
    flanks = sum(f.Area for f in wall.Shape.Faces if isinstance(f.Surface, Part.Plane)
                 and f.Area > 200) / 2 / 60  # both flat parts, seen from the side
    theory = flanks + math.pi / 2 * (r + k * t)
    check("blank as in the formula", abs(length - theory) < .01 and abs(width - 60) < 1e-3
          and abs(thick - t) < 1e-3, (length, theory, width, thick, r, k))
    lines = {name: sketch.Shape for name, sketch in sheet._sketches(flat)}
    check("bend lines lie on the flat part", all(
        max(flat.Shape.distToShape(Part.Vertex(v.Point))[0] for v in s.Vertexes) < 1e-3
        for n, s in lines.items() if n in ("OUTLINE", "BEND")), list(lines))
    names = list(flat.UnfoldSketches)
    check("sketches stay the same", sheet.unfold(body) == flat and flat.UnfoldSketches == names,
          (names, flat.UnfoldSketches))
    check("tells the size", "60" in sheet.asker().hint.text(), sheet.asker().hint.text())
    path = os.path.join(OUT, "flat.dxf")
    sheet.write_dxf(flat, path)
    text = open(path).read().split("\n")
    check("DXF has its layers", text.count("OUTLINE") > 4 and text.count("BEND") > 1,
          [(n, text.count(n)) for n in sheet.LAYERS])
    Gui.runCommand("FeatureFlow_Sheet_flat")
    yield 300
    check("folded again", body.Visibility and not flat.Visibility)

    # A hole through a sketch on the sheet, then the flat pattern follows.
    hole = body.newObject("Sketcher::SketchObject", "Hole")
    face = max((f.Area, f"Face{i}") for i, f in enumerate(wall.Shape.Faces, 1)
               if isinstance(f.Surface, Part.Plane))[1]
    hole.AttachmentSupport, hole.MapMode = [(wall, (face,))], "FlatFace"
    doc.recompute()
    center = hole.Placement.inverse().multVec(V(40, 30, hole.Placement.Base.z))
    hole.addGeometry(Part.Circle(V(center.x, center.y, 0), V(0, 0, 1), 8))
    doc.recompute()
    before = wall.Shape.Volume
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(hole)
    Gui.runCommand("FeatureFlow_Sheet_cut")
    yield from accept()
    check("cutout", abs(before - body.Tip.Shape.Volume - math.pi * 64 * t) < .5,
          (before, body.Tip.Shape.Volume, body.Tip.Name))
    edge = next(f"Edge{i}" for i, e in enumerate(body.Tip.Shape.Edges, 1)
                if abs(e.CenterOfMass.x) < 1e-6 and e.Length > 50)
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(doc.Name, body.Name, body.Tip.Name + "." + edge)
    Gui.runCommand("FeatureFlow_Sheet_hem")
    yield from accept()
    check("hem", body.Tip.Shape.isValid() and "Hem" in body.Tip.Name, body.Tip.Name)
    flat = sheet.unfold(body)
    sheet.write_dxf(flat, path)
    text = open(path).read().split("\n")
    check("flat pattern follows", "CIRCLE" in text and "CUTOUT" in text
          and sheet.size(flat)[0] > length and text.count("BEND") > 2,
          (sheet.size(flat), [(n, text.count(n)) for n in sheet.LAYERS]))
    check("one flat pattern", len([o for o in doc.Objects if sheet._is_flat(o)]) == 1)
    sheet.toggle_flat()
    yield 200
    if not HIDDEN:
        shot("sheet_flat")
    sheet.toggle_flat()

    doc = App.newDocument("Channel")  # without a body
    Gui.runCommand("FeatureFlow_Sheet_profile")
    yield from accept()
    check("standard profile", any(len(o.Shape.Solids) == 1 for o in doc.Objects
                                  if hasattr(o, "Shape")), [o.Name for o in doc.Objects])
    Gui.Selection.clearSelection()
    sheet.toggle_flat()
    yield 300
    owner = sheet.sheet()
    check("it unfolds, too", owner and sheet.flat_showing(owner), sheet.asker().hint.text())
    Gui.runCommand("FeatureFlow_Sheet_hem")
    yield 200
    QtWidgets.QApplication.sendEvent(mw, QtGui.QKeyEvent(
        QtCore.QEvent.KeyPress, QtCore.Qt.Key_Escape, QtCore.Qt.NoModifier))
    check("Esc ends asking", not sheet.asker().waiting())

    def plate(name):
        """A body with a flat sheet, and a function that makes a sketch on top of it."""
        new = App.newDocument(name)
        part = new.addObject("PartDesign::Body", "Body")
        Gui.ActiveDocument.ActiveView.setActiveObject("pdbody", part)
        rectangle(part.newObject("Sketcher::SketchObject", "Outline"), 0, 0, 100, 60)
        new.recompute()
        Gui.Selection.clearSelection()
        Gui.runCommand("FeatureFlow_Sheet_base")
        return new, part

    def drawn(part, geometry, corner):
        """A sketch on the largest face with lines given by points of the sheet."""
        on = part.newObject("Sketcher::SketchObject", "On")
        top = max((f.CenterOfMass.z, f"Face{i}") for i, f in enumerate(part.Tip.Shape.Faces, 1)
                  if f.Area > 5000)
        on.AttachmentSupport, on.MapMode = [(part.Tip, (top[1],))], "FlatFace"
        part.Document.recompute()
        back = on.Placement.inverse()
        points = [back.multVec(V(x, y, top[0])) for x, y in geometry]
        for a, b in zip(points, points[1:] + points[:1] if corner else points[1:]):
            on.addGeometry(Part.LineSegment(a, b))
        part.Document.recompute()

    doc, body = plate("Tab")
    yield from accept()
    before = body.Tip.Shape.Volume
    drawn(body, [(100, 20), (120, 20), (120, 40), (100, 40)], True)
    Gui.runCommand("FeatureFlow_Sheet_tab")  # takes the unused sketch
    yield from accept()
    check("tab", abs(body.Tip.Shape.Volume - before - 400) < 1 and len(body.Tip.Shape.Solids) == 1,
          (body.Tip.Name, body.Tip.Shape.Volume - before, sheet.asker().hint.text()))

    doc, body = plate("Fold")
    yield from accept()
    drawn(body, [(60, -5), (60, 65)], False)
    Gui.runCommand("FeatureFlow_Sheet_fold")
    yield from accept()
    check("sketched bend", body.Tip.Shape.BoundBox.ZLength > 30, (
        body.Tip.Name, body.Tip.Shape.BoundBox, sheet.asker().hint.text()))
    sheet.toggle_flat()
    yield 200
    flat = sheet.flat_of(body)
    check("its blank is the sheet again", flat and abs(sheet.size(flat)[0] - 100) < .2,
          flat and sheet.size(flat))

    doc = App.newDocument("Solid")
    solid = doc.addObject("Part::Feature", "Block")
    solid.Shape = Part.makeCone(20, 8, 30)
    doc.recompute()
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(solid)
    sheet.toggle_flat()
    yield 300
    check("tells that a cone does not unfold", sheet.asker().hint.isVisible()
          and not any(sheet._is_flat(o) for o in doc.Objects) and solid.Visibility,
          sheet.asker().hint.text())
    solid.Shape = Part.makeBox(40, 30, 20)
    doc.recompute()
    Gui.Selection.clearSelection()
    Gui.runCommand("FeatureFlow_Sheet_convert")
    yield 200
    Gui.Selection.addSelection(solid, "Face6")
    yield 600
    check("convert opens", bool(Gui.Control.activeDialog()))
    Gui.Control.closeDialog()
    c.ribbon.show_tab("features")


def motion_steps():
    """A slider crank and a pendulum made with mates, compared with formulas."""
    import numpy as np

    from freecad.FeatureFlow import controller, mates, motion, simulation

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()

    def rod(radius, height, at):
        return Part.makeCylinder(radius, height, at, V(0, 1, 0))

    def assemble(name, shapes):
        doc = App.newDocument(name)
        assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
        assembly.Type = "Assembly"
        links = {}
        for label, shape in shapes.items():
            source = doc.addObject("Part::Feature", label + "Part")
            source.Shape, source.Visibility = shape, False
            links[label] = assembly.newObject("App::Link", label)
            links[label].LinkedObject = source
        doc.recompute()
        Gui.ActiveDocument.setEdit(assembly)
        _joints, utils = mates._modules()

        def pick(label, test):
            for i, f in enumerate(links[label].LinkedObject.Shape.Faces, 1):
                if test(f):
                    ref = [links[label], [f"Face{i}", f"Face{i}"]]
                    return mates.Entity(ref, mates._kind(utils, ref))
            raise ValueError(label)

        def bore(label, x, radius):
            return pick(label, lambda f: f.Surface.TypeId == "Part::GeomCylinder"
                        and abs(f.Surface.Radius - radius) < .01
                        and abs(f.Surface.Center.x - x) < .01)

        def flat(label, axis, place):
            return pick(label, lambda f: f.Surface.TypeId == "Part::GeomPlane"
                        and abs(abs(f.normalAt(0, 0)[axis]) - 1) < 1e-6
                        and abs(f.CenterOfMass[axis] - place) < .01)

        def mate(key, one, two):
            found = mates.apply(assembly, key, [one, two])
            check(f"mate {key}", len(list(mates._real_joints(assembly))) > 0, found)

        return doc, assembly, links, bore, flat, mate

    def study_of(assembly):
        Gui.ActiveDocument.resetEdit()
        c.ribbon.show_tab("simulation")
        yield 300
        panel = c.simulation()
        panel.start_button.click()
        yield 200
        panel.choose_study("motion")

    def run(panel):
        panel.refresh()
        panel.run_button.click()
        yield 50
        for _i in range(900):
            if not panel.runner.running():
                break
            yield 50
        yield 100

    doc, assembly, links, bore, flat, mate = assemble("Crank", {
        "Base": Part.makeBox(40, 10, 40, V(-20, -22, -20)).cut(rod(6, 10, V(0, -22, 0))).fuse(
            Part.makeBox(98, 44, 8, V(60, -22, -28))).fuse(
                Part.makeBox(50, 10, 8, V(15, -22, -28))).removeSplitter(),  # leaves room for the rod
        "Crank": rod(6, 22, V(0, -22, 0)).fuse(Part.makeBox(30, 6, 16, V(0, -6, -8))).fuse(
            rod(5, 14, V(30, -6, 0))).removeSplitter(),
        "Rod": Part.makeBox(100, 6, 10, V(30, 0, -5)).fuse(rod(9, 6, V(30, 0, 0))).fuse(
            rod(9, 6, V(130, 0, 0))).cut(rod(5, 6, V(30, 0, 0))).cut(
                rod(5, 6, V(130, 0, 0))).removeSplitter(),
        "Piston": Part.makeBox(20, 10, 40, V(120, 8, -20)).fuse(
            rod(5, 20, V(130, -10, 0))).removeSplitter()})
    mate("concentric", bore("Base", 0, 6), bore("Crank", 0, 6))
    mate("coincident", flat("Base", 1, -22), flat("Crank", 1, -22))
    mate("concentric", bore("Crank", 30, 5), bore("Rod", 30, 5))
    mate("coincident", flat("Crank", 1, 0), flat("Rod", 1, 0))
    mate("concentric", bore("Rod", 130, 5), bore("Piston", 130, 5))
    mate("coincident", flat("Base", 2, -20), flat("Piston", 2, -20))
    yield from study_of(assembly)
    panel, study = c.simulation(), simulation.study()
    check("chosen", simulation.study_kind(study) == "motion" and panel.fixed_card.isHidden())
    check("gravity is enough", not simulation.missing(study), simulation.missing(study))
    simulation.set_option(study, simulation.GRAVITY, "")
    check("something has to drive it", bool(simulation.missing(study)))
    panel.add_drive("speed")
    check("motor at the fixed part", len(motion.drives(study)) == 1 and motion.drives(study)[0][
        "joint"] == next(mates._real_joints(assembly)).Name, motion.drives(study))
    simulation.apply(study, "force", ["Piston." + flat("Piston", 0, 140).ref[1][0]], 200.)
    yield 200
    yield from run(panel)
    check("calculated", panel.view.shown() and not panel._message, panel._message)
    data = panel.view.data()
    turned = 2 * np.pi * data["times"]
    want = 30 * np.cos(turned) + np.sqrt(100 ** 2 - (30 * np.sin(turned)) ** 2) - 130
    move = data["places"][:, 3, 0] - data["places"][0, 3, 0]
    check("piston moves as in the formula", abs(move - want).max() < 1e-6, abs(move - want).max())
    # The energy that comes from the motor and the force is that of the moving parts.
    energy = 0
    for i, (item, shape) in enumerate(simulation.members(study)):
        rho = 7850e-12
        spin = np.einsum("kji,kj->ki", data["turns"][:, i], data["spins"][:, i])
        inertia = np.array(shape.Solids[0].MatrixOfInertia.A).reshape(4, 4)[:3, :3] * rho
        energy = energy + .5 * rho * shape.Volume * (data["speeds"][:, i] ** 2).sum(1) + .5 * (
            np.einsum("ki,ij,kj->k", spin, inertia, spin))
    torque = data["held"][:, data["motors"][0][0]]
    given = torque * 2 * np.pi - 200 * data["speeds"][:, 3, 0]
    change = np.gradient(energy, data["times"])
    check("motor torque fits the energy", abs(given - change)[2:-2].max() < .01 * abs(
        torque * 2 * np.pi).max(), abs(given - change)[2:-2].max())
    for field in ("motor", "force", "travel", "speed"):
        panel.show_curve(field)
        check("curve " + field, panel._curve == field and panel.timeline.isVisible())
    panel.show_moment(50)
    points = panel.view._now[data["solid"] == 3]
    check("the piston is shown where it is",
          abs(points[:, 0].min() - 120 - want[50]) < 1e-3, points[:, 0].min())
    page = panel._scroll.widget()
    check("panel fits", page.sizeHint().height() <= panel._scroll.viewport().height()
          and page.minimumSizeHint().width() <= panel._scroll.viewport().width(),
          (page.sizeHint().height(), page.minimumSizeHint().width()))
    panel._play()
    yield 300
    check("plays", panel.view.playing() and panel.view.moment > 50)
    panel._play()
    arrows = simulation.active(study, "force")[0][0].ViewObject.SwitchNode.whichChild
    away = arrows.getValue() == -1
    panel.view.hide()
    check("arrows do not stay behind", away and arrows.getValue() != -1)
    panel.show_result()
    res = simulation.result(study, "motion")
    check("result is current", not simulation.outdated(study, res))
    motion.change_drive(study, 0, value=90.)
    check("changed motor is noticed", simulation.outdated(study, res))
    doc.undo()
    check("undo", motion.drives(study)[0]["value"] == 60)
    motion.add_drive(study, "speed", motion.drivable(assembly)[1])
    yield from run(panel)
    check("two motors block each other", bool(panel._message), panel._message)
    check("model stays where it was", links["Piston"].Placement.Base.Length < 1e-6)

    doc, assembly, links, bore, flat, mate = assemble("Pendulum", {
        "Base": Part.makeBox(20, 10, 20, V(-10, -10, -10)).cut(rod(4, 10, V(0, -10, 0))),
        "Arm": Part.makeBox(100, 5, 10, V(0, 0, -5)).fuse(rod(4, 15, V(0, -10, 0))).removeSplitter()})
    mate("concentric", bore("Base", 0, 4), bore("Arm", 0, 4))
    mate("coincident", flat("Base", 1, 0), flat("Arm", 1, 0))
    yield from study_of(assembly)
    study = simulation.study()
    joint = next(mates._real_joints(assembly))
    yield from run(panel)
    data = panel.view.data()
    arm = links["Arm"].LinkedObject.Shape.Solids[0]
    center = arm.CenterOfMass
    reach = math.hypot(center.x, center.z)
    inertia = arm.MatrixOfInertia.A22 / arm.Volume + reach ** 2
    fast = math.sqrt(2 * 9810 * reach / inertia)  # at the lowest point
    found = abs(data["spins"][:, 1, 1]).max()
    check("pendulum is as fast as in the formula", abs(found / fast - 1) < .002, (found, fast))
    weight = arm.Volume * 7850e-12
    load = weight * (9810 + fast ** 2 * reach)
    check("force in its bearing", abs(data["force"][:, 0].max() / load - 1) < .005,
          (data["force"][:, 0].max(), load))
    joint.EnableAngleMax, joint.EnableAngleMin = True, True
    joint.AngleMax, joint.AngleMin = 40, -40
    doc.recompute()
    check("limits are noticed", simulation.outdated(study, simulation.result(study, "motion")))
    motion.add_drive(study, "damper")
    motion.change_drive(study, 0, value=.001)
    yield from run(panel)
    data = panel.view.data()
    end = abs(math.degrees(data["axes"][-1, 0] - data["axes"][0, 0]))
    check("rests at its end stop", abs(end - 40) < 1, (end, panel._message))

    # Loose parts that hit each other: a ball, a pin above a hole, and a block that a hammer hits.
    doc, assembly, links, bore, flat, mate = assemble("Hits", {
        "Base": Part.makeBox(300, 100, 20, V(-150, -50, -20)).cut(
            Part.makeCylinder(5.2, 15, V(-60, 0, -15))).fuse(
                Part.makeBox(10, 10, 130, V(20, 40, 0))).cut(rod(4, 10, V(25, 40, 120))
                                                            ).removeSplitter(),
        "Hammer": Part.makeBox(10, 10, 115, V(20, 30, 10)).fuse(
            Part.makeBox(10, 40, 10, V(20, 0, 10))).fuse(rod(4, 20, V(25, 30, 120))).removeSplitter(),
        "Ball": Part.makeSphere(10, V(-120, 0, 60)),
        "Pin": Part.makeCylinder(5, 30, V(-60, 0, 5)),
        "Block": Part.makeBox(30, 30, 30, V(45, -10, 0))})
    mate("concentric", bore("Base", 25, 4), bore("Hammer", 25, 4))
    mate("coincident", flat("Base", 1, 40), flat("Hammer", 1, 40))
    check("only the base is fixed", motion.grounded(assembly) == {links["Base"].Name})
    yield from study_of(assembly)
    study = simulation.study()
    check("collisions are on", simulation.option(study, simulation.COLLIDE)
          and panel.collide_box.isVisible() and panel.collide_box.isChecked())
    simulation.set_option(study, simulation.BOUNCE, .6)
    simulation.set_option(study, simulation.SPAN, .6)
    motion.add_drive(study, "force")
    motion.change_drive(study, 0, value=-.1)
    yield from run(panel)
    check("collisions calculated", panel.view.shown() and not panel._message,
          (panel._message, simulation.missing(study)))
    data = panel.view.data()
    order, t = [str(n) for n in data["members"]], data["times"]
    ball, pin, block = (data["places"][:, order.index(n)] for n in ("Ball", "Pin", "Block"))
    fall = math.sqrt(2 * 50 / 9810)
    first = (t > fall + .01) & (t < 2.2 * fall - .01)
    check("ball bounces as high as in the formula", abs(ball[first, 2].max() - 10 - 18) < 1,
          ball[first, 2].max() - 10)
    check("ball does not sink in", ball[:, 2].min() > 9.95, ball[:, 2].min())
    check("pin falls into its hole", abs(pin[-1, 2]) < .2 and abs(pin[-1, 0] + 60) < .3, pin[-1])
    check("block is hit and slides", abs(block[-1, 0] - 60) > 1 and abs(block[-1, 2] - 15) < .1,
          block[-1])
    push = {tuple(p): k for k, p in motion.touches(data)}
    check("contacts are listed", ("Base", "Ball") in push and ("Hammer", "Block") in push, push)
    panel._joint = push["Base", "Ball"]
    panel.show_curve("force")
    values, _unit = motion.curve(data, "force", panel._joint)
    weight = 4 / 3 * math.pi * 1000 * 7850e-12 * 9810
    check("contact force over time carries the ball", panel.joint_box.currentData() == panel._joint
          and abs(values.mean() / weight - 1) < .1, (values.mean(), weight))
    check("panel still fits", page.sizeHint().height() <= panel._scroll.viewport().height(),
          (page.sizeHint().height(), panel._scroll.viewport().height()))
    doc.saveAs(OUT + "/hits.FCStd")
    simulation.set_option(study, simulation.COLLIDE, False)
    check("switch changes the result", simulation.outdated(study, simulation.result(
        study, "motion")))
    yield from run(panel)
    ball = panel.view.data()["places"][-1, order.index("Ball")]
    check("without collisions it falls through", ball[2] < -500, ball)
    simulation.set_option(study, simulation.COLLIDE, True)
    links["Block"].Placement.Base = V(-180, 0, -5)
    doc.recompute()
    yield from run(panel)
    check("overlap is told", len(panel.view.data()["inside"]) == 1 and "Block" in
          panel.verdict.text(), (panel.verdict.text(), panel._message))


def axes_steps():
    """Axes of robots by mouse: each link follows the pointer, and the place becomes a point."""
    import numpy as np

    from freecad.FeatureFlow import controller, robot, robotdrag, settings

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    c.window.isActiveWindow = lambda: True  # FeatureFlow rests behind other windows
    c.ribbon.show_tab("robot")
    yield 300
    panel, tap = c.robots(), QtTest.QTest
    drag, event = panel.drag, QtCore.QEvent

    def send(kind, at, button=Qt.NoButton, held=Qt.NoButton, mods=Qt.NoModifier):
        """at: real pixels from the lower left, as in the code."""
        port = drag._port
        scale = port.devicePixelRatioF()
        place = QtCore.QPointF(at[0] / scale, (port.height() * scale - 1 - at[1]) / scale)
        QtWidgets.QApplication.sendEvent(port, QtGui.QMouseEvent(
            kind, place, port.mapToGlobal(place), button, held, mods))

    def pull(start, ends, mods=Qt.ShiftModifier, release=True):
        send(event.MouseMove, start)
        send(event.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton)
        for end in ends:
            send(event.MouseMove, end, Qt.NoButton, Qt.LeftButton, mods)
        if release:
            send(event.MouseButtonRelease, ends[-1], Qt.LeftButton)

    def visible(owner):
        """{number of the link: pixels where it is in front}"""
        view, out = Gui.ActiveDocument.ActiveView, {}
        wide, high = view.getSize()
        for x in range(0, wide, 9):
            for y in range(0, high, 9):
                found = view.getObjectInfo((x, y))
                number = robotdrag.link_of(owner, found) if found else None
                if number is not None:
                    out.setdefault(number, []).append(((x, y), V(found["x"], found["y"], found["z"])))
        return out

    for kind, count in (("scara", 4), ("five", 5), ("six", 6)):
        App.newDocument("Axes_" + kind)
        yield 200
        panel.refresh()
        panel.kind_buttons[kind].click()
        yield 300
        owner, view, before = panel.owner(), Gui.ActiveDocument.ActiveView, None
        while view.getCamera() != before:  # it still turns to the robot
            before = view.getCamera()
            yield 400
        drag.choose(None)
        seen = visible(owner)
        check(f"{kind}: all links can be taken", set(seen) >= set(range(1, count + 1)), {
            k: len(s) for k, s in seen.items()})
        for number in range(1, count + 1):
            drag.choose(None)
            home = robot.joints(owner)
            spots = seen.get(number) or []
            if not spots:
                continue
            axis = robotdrag.Axis(owner, number - 1)
            way, center = V(*axis.way), V(*axis.center)

            def near(s):  # how far 12 degrees go in the picture
                there = center + App.Rotation(way, 12).multVec(s[1] - center)
                return math.dist(robotdrag.spot(view, there), s[0])

            def taken(s):  # where the spot itself is in the picture, this link is in front, too
                x, y = robotdrag.spot(view, s[1])
                found = view.getObjectInfo((int(round(x)), int(round(y))))
                return bool(found) and robotdrag.link_of(owner, found) == number

            sure = [s for s in spots if taken(s)]
            spots = sure or spots
            at, place = max(spots, key=near) if number % 2 else spots[len(spots) // 2]
            at = robotdrag.spot(view, place)  # an edge is found from some pixels away, too
            by = (12 if home[number - 1] + 12 < axis.info["high"] else -12) if axis.turn else 40
            link = App.ActiveDocument.getObject(robot.data(owner)["links"][number][0])
            own = link.getGlobalPlacement().inverse().multVec(place)
            # Where the place will be in the picture once the axis has moved by that much.
            goal = V(*axis.center) + App.Rotation(way, by).multVec(place - V(*axis.center)) if (
                axis.turn) else place + way * by
            end = robotdrag.spot(view, goal)
            pull_ = robotdrag.Pull(axis, view, np.array(place), at)
            follows = not axis.turn or pull_._round
            if not follows:  # taken right at the axis, which turns as the side in front moves
                end = np.array(at) + pull_._way / np.linalg.norm(pull_._way) * 50
            pull(at, [np.array(at) + (end - at) * s for s in (.25, .5, .75, 1)])
            now = robot.joints(owner)
            others = [i for i in range(count) if i != number - 1]
            check(f"{kind}: only A{number} moves", abs(now[number - 1] - home[number - 1]) > .05
                  and np.allclose(np.array(now)[others], np.array(home)[others])
                  and drag.axis == number - 1, (home, now))
            if follows:
                there = robotdrag.spot(view, link.getGlobalPlacement().multVec(own))
                check(f"{kind}: A{number} follows the pointer", math.dist(there, end) < 4
                      and abs(now[number - 1] - home[number - 1] - by) < 4,
                      (there, end, now[number - 1] - home[number - 1], by))
            else:
                check(f"{kind}: A{number} turns with the pointer",
                      3 < now[number - 1] - home[number - 1] < 90, now[number - 1] - home[number - 1])
            panel.go_home()

    wide, high = view.getSize()
    check("the navigation cube stays free", drag._on_cube((wide - 60, high - 60))
          and not drag._on_cube((wide / 2, high / 2)) and not drag._on_cube((60, 60)))

    # the ring itself, limits, steps, Escape
    panel.go_home()
    yield 100
    home = robot.joints(owner)
    for number in range(6):
        drag.choose(number)
        axis = robotdrag.Axis(owner, number)
        step = 15 if axis.value < 100 else -15
        pull(robotdrag.spot(view, axis.at(axis.value)),
             [robotdrag.spot(view, axis.at(axis.value + step * s)) for s in (.5, 1)])
        got = robot.joints(owner)[number] - home[number]
        flat = abs(robotdrag.ray(view, robotdrag.spot(view, axis.center))[1] @ axis.way) < (
            robotdrag.FLAT)
        check(f"ring of A{number + 1}", got * step > 0 and (flat or abs(got - step) < 1.5), (got, step))
        panel.go_home()
    drag.choose(0)
    axis = robotdrag.Axis(owner, 0)
    start = robotdrag.spot(view, axis.at(0))
    far = [robotdrag.spot(view, axis.at(x)) for x in range(20, 241, 20)]
    pull(start, far, Qt.NoModifier, False)
    check("stops at the limit", robot.joints(owner)[0] == axis.info["high"] and drag._stopped)
    shot("axes_limit")
    send(event.MouseMove, robotdrag.spot(view, axis.at(100.3)), Qt.NoButton, Qt.LeftButton)
    check("whole degrees, and back from the limit", robot.joints(owner)[0] in (99., 100., 101.)
          and not drag._stopped, robot.joints(owner))
    tap.keyClick(drag._area, Qt.Key_Escape)
    check("Escape puts it back", np.allclose(robot.joints(owner), home) and drag._pull is None,
          robot.joints(owner))
    send(event.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton)
    send(event.MouseButtonRelease, start, Qt.LeftButton)
    check("a click only chooses", np.allclose(robot.joints(owner), home) and drag.bar.isVisible())

    # keeping the place as a point
    for kind in ("ptp", "lin"):
        drag.choose(0)
        now = robotdrag.Axis(owner, 0)
        pull(robotdrag.spot(view, now.at(now.value)), [robotdrag.spot(view, now.at(now.value + 20))])
        drag.teach_buttons[kind].click()
        step = robot.steps(owner)[-1]
        check(f"kept with {kind}", step["kind"] == kind and np.allclose(
            step["joints"], robot.joints(owner)), step)
    drag.choose(1)
    panel.jog_rows[2][4].lineEdit().selectAll()
    tap.keyClicks(panel.jog_rows[2][4], "5")
    tap.keyClick(panel.jog_rows[2][4], Qt.Key_Return)
    check("typed in the panel", robot.joints(owner)[2] == 5, robot.joints(owner))
    drag.field.lineEdit().selectAll()
    tap.keyClicks(drag.field, "-10")
    tap.keyClick(drag.field, Qt.Key_Return)
    check("typed value", robot.joints(owner)[1] == -10, robot.joints(owner))
    drag.over_button.click()
    check("the point moves here", len(robot.steps(owner)) == 2
          and robot.steps(owner)[1]["joints"][1] == -10, drag.over_button.text())
    drag.teach_buttons["circ"].click()
    check("arc waits for its end", drag.teach_buttons["circ"].text() == "+ CIRC 2/2"
          and len(robot.steps(owner)) == 2)
    now = robotdrag.Axis(owner, 0)
    drag.choose(0)
    pull(robotdrag.spot(view, now.at(now.value)), [robotdrag.spot(view, now.at(now.value + 20))])
    drag.teach_buttons["circ"].click()
    check("kept with circ", robot.steps(owner)[-1]["kind"] == "circ")
    yield 600
    shot("axes_six")
    if not HIDDEN:  # macOS cannot draw a view without a window
        view.saveImage(os.path.join(OUT, "axes_view.png"), 1200, 800)

    # everything else goes on to FreeCAD
    cube = App.ActiveDocument.addObject("Part::Box", "Cube")
    cube.Placement.Base = V(300, -500, 0)
    cube.Length = cube.Width = cube.Height = 120
    App.ActiveDocument.recompute()
    yield 200
    home, at = robot.joints(owner), robotdrag.spot(view, V(360, -500, 60))
    Gui.Selection.clearSelection()
    if not HIDDEN:  # FreeCAD's navigation cube needs a window as soon as the mouse moves
        pull(at, [at + 1], Qt.NoModifier)
        yield 100
        check("other parts can still be chosen", [o.Name for o in Gui.Selection.getSelection()] == ["Cube"]
              and robot.joints(owner) == home, Gui.Selection.getSelection())
    Gui.Selection.clearSelection()
    panel.play()
    yield 300
    check("out of the way while the program runs", not drag.bar.isVisible()
          and drag.ring._root is None)
    panel.play()
    owner.Placement = App.Placement(V(100, 50, 0), App.Rotation(V(0, 0, 1), 40))
    panel.go_home()
    yield 200
    drag.choose(0)
    now = robotdrag.Axis(owner, 0)
    pull(robotdrag.spot(view, now.at(0)), [robotdrag.spot(view, now.at(x)) for x in (10, 25)])
    check("a robot elsewhere, too", abs(robot.joints(owner)[0] - 25) < 1.5, robot.joints(owner))
    drag.choose(0)
    other = App.newDocument("Axes_other")  # the view behind it goes away with the mode on
    yield 600
    check("not in another document", not drag.bar.isVisible())
    App.closeDocument(other.Name)
    yield 600
    drag.choose(0)
    App.closeDocument(App.ActiveDocument.Name)
    yield 900
    owner = panel.owner()
    check("view closed meanwhile", owner is not None and owner.Document == App.ActiveDocument)
    drag.choose(0)
    yield 100
    check("the bar is for the robot in front", drag.bar.isVisible() and len(drag.buttons) == len(
        robot.joints(owner)), owner.Label)
    panel.drag_button.click()
    yield 100
    check("switched off", not settings.get("AxisDrag") and drag._port is None
          and not drag.bar.isVisible() and drag.ring._root is None)
    Gui.runCommand("FeatureFlow_Robot_drag")
    check("and on again", drag.bar.isVisible() and panel.drag_button.isChecked())
    c.ribbon.show_tab("features")
    yield 200
    check("gone with the tab", not drag.bar.isVisible() and drag._port is None)


def robot_steps():
    """Robots with 4, 5 and 6 axes: by hand, taught points, a program that carries a part."""
    import numpy as np

    from freecad.FeatureFlow import controller, mates, robot, robotshapes
    from freecad.FeatureFlow.solver import kinematics

    mw = Gui.getMainWindow()
    mw.resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    c.ribbon.show_tab("robot")
    yield 300
    panel = c.robots()
    check("panel opens with its tab", c.guiding() and panel.start_card.isVisible()
          and c.context() == "robot")

    def row(number, side):
        return panel.jog_rows[number][3 if side > 0 else 1]

    def bodies(owner):
        """Where the tool is according to the bodies in the model, not the calculation."""
        info = robot.data(owner)
        last = App.ActiveDocument.getObject(info["links"][-1][0])
        flange = App.Placement(V(*info["flange"][:3]), App.Rotation(*info["flange"][3:]))
        return last.getGlobalPlacement().multiply(flange).multVec(V(*info["tool"][:3]))

    for kind, count in (("scara", 4), ("five", 5), ("six", 6)):
        doc = App.newDocument("Robot_" + kind)
        yield 200
        panel.refresh()
        panel.kind_buttons[kind].click()
        yield 200
        owner = panel.owner()
        check(f"{kind}: made", owner and len(robot.data(owner)["axes"]) == count and all(
            o.Shape.isValid() for o in owner.Group), owner and [
                o.Label for o in owner.Group if not o.Shape.isValid()])
        check(f"{kind}: one row for each axis", sum(
            r[0].isVisible() for r in panel.jog_rows) == count)
        check(f"{kind}: tool is at the finger tips",
              (bodies(owner) - robot.tip(owner).Base).Length < 1e-6)
        before = robot.joints(owner)
        panel._step = 10.
        row(0, 1).click()
        check(f"{kind}: axis moves by the step",
              abs(robot.joints(owner)[0] - before[0] - 10) < 1e-6)
        row(0, -1).click()
        panel.set_mode("space")
        for number, way in enumerate((V(10, 0, 0), V(0, 10, 0), V(0, 0, 10))):
            start = robot.tip(owner)
            row(number, 1).click()
            end = robot.tip(owner)
            check(f"{kind}: tool goes straight {number}",
                  (end.Base - start.Base - way).Length < .01
                  and (count == 5 or end.Rotation.isSame(start.Rotation, 1e-4))
                  and (bodies(owner) - end.Base).Length < 1e-6, (start, end, panel._message))
            row(number, -1).click()
        start = robot.tip(owner)
        row(3, 1).click()
        end = robot.tip(owner)
        turned = math.degrees((end.Rotation * start.Rotation.inverted()).Angle)
        check(f"{kind}: tool turns on the spot", (end.Base - start.Base).Length < .01
              and abs(turned - 10) < .01, turned)
        row(3, -1).click()
        row(5, 1).click()
        check(f"{kind}: tilting", bool(panel._message) == (count != 6), panel._message)
        if count == 6:
            row(5, -1).click()
        shot("robot_" + kind)
        panel.set_mode("axes")
        check(f"{kind}: stops at the limit", (robot.set_axis(owner, 0, 999) or robot.joints(
            owner)[0]) == robot.data(owner)["axes"][0]["high"])
        panel.go_home()

    # a program with the six axes: fetch a cube and put it down elsewhere
    cube = doc.addObject("Part::Box", "Cube")
    cube.Length = cube.Width = cube.Height = 40
    home = robot.tip(owner).Base
    cube.Placement.Base = V(home.x - 20, 180, 60)
    grab = V(home.x, 200, 80)
    doc.recompute()
    panel.teach_buttons["ptp"].click()

    def go(place):
        for number, value in enumerate(place):
            panel._by_hand(lambda o, n=number, v=value: robot.type_pose(o, n, v, "robot"))
        check(f"typed place {tuple(place)}", (robot.tip(owner).Base - place).Length < .01,
              panel._message)

    go(grab + V(0, 0, 120))
    panel.teach("ptp")
    go(grab)
    panel.teach("lin")
    panel.teach("close")
    go(grab + V(0, 0, 120))
    panel.teach("lin")
    go(V(home.x + 60, 0, 260))
    panel.teach("circ")
    check("arc asks for its end", panel._over is not None and "2/2" in panel.teach_buttons[
        "circ"].text() and len(robot.steps(owner)) == 5)
    go(grab + V(0, -400, 120))
    panel.teach("circ")
    go(grab + V(0, -400, 0))
    panel.teach("lin")
    panel.teach("open")
    panel.teach("wait")
    go(grab + V(0, -400, 120))
    panel.teach("lin")
    yield 200
    found = robot.steps(owner)
    check("steps in order", [s["kind"] for s in found] == [
        "ptp", "ptp", "lin", "close", "lin", "circ", "lin", "open", "wait", "lin"], found)
    names = [s["name"] for s in found if "name" in s]
    check("points have their own names", len(set(names)) == len(names), names)
    plan = robot.plan(owner)
    check("program works", plan["problems"] == [] and plan["done"] == 10, plan["problems"])
    tips = plan["tips"][:, :3, 3]
    down = tips[plan["step"] == 2]
    check("line is straight", np.abs(down[:, :2] - [grab.x, grab.y]).max() < .05,
          np.abs(down[:, :2] - [grab.x, grab.y]).max())
    speed = np.linalg.norm(np.diff(down, axis=0), axis=1).max() / (plan["times"][1])
    check("speed as wanted", abs(speed - 250) < 3, speed)
    center, _n, _angle, radius = kinematics.arc(*(np.array(p) for p in (
        grab + V(0, 0, 120), V(home.x + 60, 0, 260), grab + V(0, -400, 120))))
    off = np.abs(np.linalg.norm(tips[plan["step"] == 5] - center, axis=1) - radius).max()
    check("arc is round", off < .1, off)

    takes = robot.carried(owner, plan)
    check("gripper takes the cube", [t[0] for t in takes] == [cube], takes)
    end = robot.carried_at(owner, plan, takes, len(plan["times"]) - 1)[cube]
    check("cube is put down", (end.multVec(cube.Placement.Base) - cube.Placement.Base
                               - V(0, -400, 0)).Length < .05, end)

    # rounding and speed in the panel
    slow = plan["times"][-1]
    panel.list.setCurrentRow(1)
    check("step is shown for editing", panel.edit_box.isVisible()
          and panel.speed_field.value() == 50 and panel.kind_box.currentText() == "PTP")
    panel.change(blend=40.)
    panel.change(speed=100.)
    check("rounding and speed save time", robot.plan(owner)["times"][-1] < slow - .2,
          (slow, robot.plan(owner)["times"][-1]))
    doc.undo()
    doc.undo()
    check("undo", abs(robot.plan(owner)["times"][-1] - slow) < 1e-9)
    doc.redo()
    doc.redo()
    panel.refresh()

    # running
    panel.pace_box.setCurrentIndex(4)
    panel._mark_start()
    panel.play_button.click()
    yield 1500
    check("runs", panel.playing() and panel._moment > 10, panel._moment)
    panel.play_button.click()
    held = panel._moment
    yield 300
    check("pauses", not panel.playing() and panel._moment == held)
    plan = robot.plan(owner)
    panel.show_moment(int(np.flatnonzero(plan["step"] == 5).mean()))
    yield 100
    node = panel.view._transform(cube)
    seen = V(*node.translation.getValue().getValue())
    check("cube travels in the view, not in the model",
          (seen - cube.Placement.Base).Length > 50
          and (cube.Placement.Base - V(home.x - 20, 180, 60)).Length < 1e-6, seen)
    check("robot is where the plan says", np.allclose(
        robot.joints(owner), robot.shown(owner, plan["axes"][panel._moment])))
    shot("robot_run")
    Gui.runCommand("Std_ViewFitAll")
    panel.go_home()
    seen = V(*node.translation.getValue().getValue())
    check("cube is back afterwards", (seen - cube.Placement.Base).Length < 1e-4, seen)

    # collisions: on the program's way, by the carried part, of the arm with itself, by hand
    from freecad.FeatureFlow import robotclash, settings

    def searched():
        """Waits for the answer; the longest time that the window stood still."""
        panel._clash.look(owner, True)
        panel.refresh()
        begun = clock.monotonic()
        longest = 0.
        while panel._clash.busy() and clock.monotonic() - begun < 60:
            before = clock.monotonic()
            panel._search_on()
            longest = max(longest, clock.monotonic() - before)
        return clock.monotonic() - begun, longest

    def overlap(moment, one, two):
        """How much two parts of the scene share at a moment, measured by FreeCAD itself."""
        found, shapes = panel._clash.found, []
        for k in (one, two):
            _key, bare, place = found.scene.pieces[k][0]
            shape = bare.copy()
            pose = robot._from_matrix(found.ways[k][moment])
            shape.Placement = pose.multiply(place)
            shapes.append(shape)
        return shapes[0].common(shapes[1]).Volume

    import time as clock
    panel._leave_run()
    table = doc.addObject("Part::Box", "Table")
    table.Length, table.Width, table.Height = 200, 560, 40
    table.Placement.Base = V(home.x - 60, -280, 20)
    doc.recompute()
    took = searched()
    found = panel._clash.found
    check("nothing hit; the cube may lie on the table", found and not found.hits
          and not panel.run_note.isVisible(), found and [
              (found.scene.names[i], found.scene.names[j]) for i, j, _m in found.hits])
    check("quick enough", took[0] < 20 and took[1] < 1.5, took)
    wall = doc.addObject("Part::Box", "Wall")
    wall.Length, wall.Width, wall.Height = 160, 10, 190
    wall.Placement.Base = V(home.x - 20, 30, 60)
    doc.recompute()
    took = searched()
    found, plan = panel._clash.found, robot.plan(owner)
    names = [(found.scene.names[i], found.scene.names[j]) for i, j, _m in found.hits]
    check("wall is hit", any("Wall" in n for n in names) and all("Table" not in n for n in names),
          names)
    check("the carried cube hits it", any(set(n) == {"Cube", "Wall"} for n in names), names)
    right = []
    for i, j, moments in found.hits:
        for k in range(0, len(moments), 4):
            real = overlap(k, i, j)
            # Within 8 mm of way and the skin both answers are right.
            if (real > 200) != bool(moments[k]) and (real > 200 or not real and not moments[
                    max(k - 1, 0):k + 2].all()) and not moments[max(k - 2, 0):k + 3].any():
                right.append((names, k, real))
        middle = int(np.flatnonzero(moments).mean())
        check("really overlaps there", not moments[middle] or overlap(middle, i, j) > 0,
              (found.scene.names[i], found.scene.names[j]))
    check("the same as FreeCAD's own answer", not right, right)
    check("told in the panel", "Wall" in panel.run_note.text() and panel.list.item(5).toolTip(),
          panel.run_note.text())
    moment = int(np.flatnonzero(next(m for i, j, m in found.hits)).mean())
    panel.show_moment(moment)
    yield 200
    check("parts are red at that moment", len(panel.view._struck) >= 2)
    shot("robot_clash")
    if not HIDDEN:  # macOS cannot draw an image without a window
        Gui.ActiveDocument.ActiveView.saveImage(
            os.path.join(OUT, "robot_clash_view.png"), 1200, 800)
    panel.show_moment(0)
    check("and not before", not panel.view._struck)
    panel._leave_run()
    robot.put(owner, robot.shown(owner, plan["axes"][moment]))
    panel._look()
    check("by hand the cube is in its place", not panel.touch_note.isVisible())
    wall.Height, wall.Placement.Base = 900, V(250, -5, 0)
    doc.recompute()
    searched()
    panel.go_home()
    yield 100
    check("told by hand, too", panel.touch_note.isVisible() and "Wall" in panel.touch_note.text()
          and panel.view._struck, panel.touch_note.text())
    wall.Visibility = False
    searched()
    check("hidden parts do not count", not panel._clash.found.hits)
    panel.go_home()
    panel._look()
    check("nothing at home", not panel.touch_note.isVisible() and not panel.view._struck,
          panel.touch_note.text())
    robot.put(owner, [0, -60, -200, 0, 90, 0])
    panel._look()
    folded = panel.touch_note.text()
    robot.put(owner, [0, 0, 75, 0, 125, 0])
    panel._look()
    check("the arm can hit itself", folded or panel.touch_note.text(), (folded,
                                                                       panel.touch_note.text()))
    wall.Visibility = True
    panel.clash_button.click()
    yield 100
    check("can be turned off", not settings.get("Clashes") and panel._clash.found is None
          and not panel.run_note.isVisible() and not panel.touch_note.isVisible())
    panel.clash_button.click()
    doc.removeObject(wall.Name)
    doc.removeObject(table.Name)
    panel.go_home()
    yield 200

    # a camera beside the gripper
    from freecad.FeatureFlow import robotcamera

    check("no camera yet", panel.camera_add.isVisible() and not panel.picture.isVisible())
    panel.camera_add.click()
    yield 200
    camera = robotcamera.data(owner)
    check("camera is there", camera and panel.camera_row.isVisible() and "50" not in
          panel.camera_note.text()[:3], panel.camera_note.text())
    look = robotcamera.pose(owner)
    check("it looks where the gripper points", (look.Rotation.multVec(V(0, 0, 1)) - V(
        0, 0, -1)).Length < 1e-6 and (look.Rotation.multVec(V(0, -1, 0)) - V(1, 0, 0)).Length < 1e-6,
        look)
    robotcamera.store(owner, dict(camera, size=[640, 480], angle=60.))
    wide = robotcamera.field(dict(camera, angle=60.))[0]
    check("width of the picture", abs(wide - 2 * camera["distance"] * math.tan(
        math.radians(30))) < 1e-9, wide)
    cube.ViewObject.ShapeColor = (1., 0., 0.)
    stood = App.Placement(cube.Placement)
    cube.Placement = App.Placement(V(look.Base.x + 10, look.Base.y + 25, look.Base.z - 340),
                                   App.Rotation())
    doc.recompute()
    image = robotcamera.picture(owner)
    if image is None:
        check("no picture only without a window", HIDDEN)
    else:
        check("size of the picture", (image.width(), image.height()) == (640, 480))
        red = np.array([[x, y] for x in range(0, 640) for y in range(0, 480)
                        if (lambda p: p.red() > 25 and p.red() > 3 * max(p.green(), p.blue()))(
                            image.pixelColor(x, y))])
        # The corners of the cube, as a pinhole camera sees them.
        corners = np.array([list(look.inverse().multVec(v.Point)) for v in cube.Shape.Vertexes])
        spots = corners[:, :2] / corners[:, 2:] * robotcamera.focal(robotcamera.data(owner)) + [
            320, 240]
        check("the cube is where a camera would see it", len(red) and np.abs(
            red.min(axis=0) - spots.min(axis=0)).max() < 2.5 and np.abs(
                red.max(axis=0) + 1 - spots.max(axis=0)).max() < 2.5,
              len(red) and (red.min(axis=0), red.max(axis=0), spots.min(axis=0), spots.max(axis=0)))
        panel.refresh()
        yield 1300
        panel.refresh()
        check("picture over the 3D view", panel.picture.isVisible()
              and panel.picture.width() >= 180, panel.picture.geometry())
        shot("robot_camera")
    cube.Placement = stood
    doc.recompute()
    count = len(robot.steps(owner))
    panel._chosen = 2
    panel.teach("photo")
    panel._chosen = count
    panel.teach("photo")
    plan = robot.plan(owner)
    moments = robotcamera.moments(owner, plan)
    check("two photos in the program", len(moments) == 2 and plan["problems"] == []
          and [int(plan["step"][m]) for m in moments] == [3, count + 1], (moments, count))
    panel.show_moment(moments[1])
    if image is not None:
        panel._drawn = 0.
        panel._see()
        check("photo is shown", panel.picture._taking and panel.picture._text.endswith("2"),
              panel.picture._text)
        stood = robot.joints(owner)
        check("photos are written", panel.write_photos(OUT) == 2 and all(os.path.getsize(
            os.path.join(OUT, f"photo-{i}.png")) > 1000 for i in (1, 2)))
        import json
        with open(os.path.join(OUT, "photos.json"), encoding="utf-8") as file:
            facts = json.load(file)["photos"]
        there = robot._matrix(robotcamera.pose(owner, facts[0]["axes"]))
        check("and where the camera was", np.allclose(there, facts[0]["camera"], atol=1e-4)
              and facts[0]["time"] < facts[1]["time"], facts)
        check("robot is back", np.allclose(robot.joints(owner), stood))
    from freecad.FeatureFlow.robotpanel import CameraSetup
    dialog = CameraSetup(mw, owner)
    dialog.angle.setValue(30)
    dialog.show()
    yield 200
    dialog.grab().save(os.path.join(OUT, "robot_camera_setup.png"))
    dialog.accept()
    check("camera is set up", robotcamera.data(owner)["angle"] == 30)
    panel._chosen = count + 1
    panel.remove()
    panel._chosen = 3
    panel.remove()
    panel.camera_remove.click()
    yield 100
    check("camera is gone", robotcamera.data(owner) is None and not panel.picture.isVisible()
          and len(robot.steps(owner)) == count)
    doc.undo()
    panel.refresh()
    check("undo brings it back", robotcamera.data(owner) is not None)
    panel.go_home()

    # a cell that holds the robot, with a rack made of parts beside it
    cell, rack = doc.addObject("App::Part", "Cell"), doc.addObject("App::Part", "Rack")
    post = doc.addObject("Part::Box", "Post")
    post.Length, post.Width, post.Height = 20, 20, 900
    rack.addObject(post)
    rack.Placement.Base = V(250, -10, 0)
    cell.addObjects([owner, rack])
    cell.Placement = App.Placement(V(300, 100, 50), App.Rotation(V(0, 0, 1), 30))
    doc.recompute()
    searched()
    panel._look()
    check("a group in the robot's cell is hit", "Rack" in panel.touch_note.text(),
          panel.touch_note.text())
    rack.Placement.Base = V(250, 400, 0)
    doc.recompute()
    searched()
    panel._look()
    check("and is not when it stands beside", not panel.touch_note.isVisible(),
          panel.touch_note.text())
    cell.removeObject(owner)
    for name in (post.Name, rack.Name, cell.Name):
        doc.removeObject(name)
    doc.recompute()
    yield 200

    # what cannot work is said
    robot.put(owner, [170, 60, -30, 0, 60, 0])
    panel.teach("lin")
    yield 100
    check("impossible line is told", robot.plan(owner)["problems"] and panel.run_note.isVisible(),
          panel.run_note.text())
    shot("robot_problem")
    panel.remove()
    check("removed again", not robot.plan(owner)["problems"])

    # sizes
    sizes = dict(robot.data(owner)["sizes"], fore=600., grip=80.)
    robot.change(owner, sizes)
    check("new sizes", all(o.Shape.isValid() for o in owner.Group)
          and (bodies(owner) - robot.tip(owner).Base).Length < 1e-6)
    from freecad.FeatureFlow.robotpanel import Setup
    dialog = Setup(mw, owner)
    dialog.sizes["grip"].setValue(150)
    check("tool follows the gripper", dialog.tool[2].value() == 150)
    dialog.show()
    yield 200
    dialog.grab().save(os.path.join(OUT, "robot_setup.png"))
    dialog.accept()
    check("set up", robot.data(owner)["tool"][2] == 150)
    panel.go_home()
    owner.Placement = App.Placement(V(500, 0, 0), App.Rotation(V(0, 0, 1), 90))
    doc.recompute()
    check("robot elsewhere", (bodies(owner) - V(*robot.seen_from(owner, "world")[:3])).Length
          < 1e-6)
    start = V(*robot.seen_from(owner, "world")[:3])
    told = robot.jog_space(owner, 0, 10, "world")
    moved = V(*robot.seen_from(owner, "world")[:3]) - start
    check("moves along the world's X", (moved - V(10, 0, 0)).Length < .01, (told, moved))

    # saved and opened again
    path_ = os.path.join(OUT, "robot.FCStd")
    doc.saveAs(path_)
    count, where = len(robot.steps(owner)), robot.joints(owner)
    App.closeDocument(doc.Name)
    yield 600
    doc = App.openDocument(path_)
    yield 600
    panel.refresh()
    owner = panel.owner()
    check("the same after opening", owner.Document == doc and len(robot.steps(owner)) == count
          and np.allclose(robot.joints(owner), where) and panel.list.count() == count)

    # an assembly with mates as a robot
    doc = App.newDocument("Arm")
    assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
    assembly.Type = "Assembly"
    links = {}
    for label, shape in (
            ("Post", Part.makeBox(40, 40, 100, V(-20, -20, 0)).cut(
                Part.makeCylinder(8, 30, V(0, 0, 70)))),
            ("Boom", Part.makeBox(200, 30, 20, V(-15, -15, 100)).fuse(
                Part.makeCylinder(8, 30, V(0, 0, 70))).cut(
                    Part.makeCylinder(8, 20, V(150, 0, 100)))),
            ("Hand", Part.makeCylinder(8, 60, V(150, 0, 60)))):
        source = doc.addObject("Part::Feature", label + "Part")
        source.Shape, source.Visibility = shape, False
        links[label] = assembly.newObject("App::Link", label)
        links[label].LinkedObject = source
    doc.recompute()
    Gui.ActiveDocument.setEdit(assembly)
    _joints, utils = mates._modules()

    def pick(label, test):
        for i, f in enumerate(links[label].LinkedObject.Shape.Faces, 1):
            if test(f):
                ref = [links[label], [f"Face{i}", f"Face{i}"]]
                return mates.Entity(ref, mates._kind(utils, ref))
        raise ValueError(label)

    def bore(label, x):
        return pick(label, lambda f: f.Surface.TypeId == "Part::GeomCylinder"
                    and abs(f.Surface.Center.x - x) < .01)

    def flat(label, z):
        return pick(label, lambda f: f.Surface.TypeId == "Part::GeomPlane"
                    and abs(abs(f.normalAt(0, 0).z) - 1) < 1e-6 and abs(f.CenterOfMass.z - z) < .01)

    mates.apply(assembly, "concentric", [bore("Post", 0), bore("Boom", 0)])
    mates.apply(assembly, "coincident", [flat("Post", 100), flat("Boom", 100)])
    Gui.ActiveDocument.resetEdit()
    yield 200
    c.ribbon.show_tab("robot")
    yield 200
    panel = c.robots()
    panel.refresh()
    check("offers the assembly", panel.adopt_button.isVisible())
    panel.adopt()
    check("one axis is not enough", panel.owner() is None and bool(panel._message), panel._message)
    Gui.ActiveDocument.setEdit(assembly)
    mates.apply(assembly, "concentric", [bore("Boom", 150), bore("Hand", 150)])
    mates.apply(assembly, "coincident", [flat("Boom", 120), flat("Hand", 120)])
    Gui.ActiveDocument.resetEdit()
    yield 200
    c.ribbon.show_tab("robot")
    yield 200
    panel.adopt()
    owner = panel.owner()
    info = robot.data(owner) if owner else {}
    check("assembly is a robot", owner == assembly and [a["turn"] for a in info["axes"]] == [
        True, True] and info["links"] == [["Post"], ["Boom"], ["Hand"]], (panel._message, info))
    stood = links["Hand"].Placement.multVec(V(150, 0, 60))
    robot.set_axis(owner, 0, 90)
    sign = 1 if info["axes"][0]["way"][2] > 0 else -1
    now = links["Hand"].Placement.multVec(V(150, 0, 60))
    check("its parts follow", (now - V(-stood.y * sign, stood.x * sign, stood.z)).Length < 1e-6
          and (robot.tip(owner).Base - now).Length < 61, (stood, now))
    doc.recompute()
    check("and stay there", (links["Hand"].Placement.multVec(V(150, 0, 60)) - now).Length < 1e-3)
    panel.go_home()
    searched()
    panel._look()
    check("the assembly hits nothing at home", panel._clash.scene.built()
          and not panel.touch_note.isVisible(), panel.touch_note.text())
    shot("robot_assembly")
    c.ribbon.show_tab("features")
    yield 200
    check("panel closes with its tab", not c.guiding() and not panel.view.shown())


def dims_steps():
    """Ordinates with jogs, dimensions from an edge, spacing and interrupted lines."""
    from freecad.FeatureFlow import catalog, controller, drawdims, drawing, drawlayout, drawtool

    mw = Gui.getMainWindow()
    mw.resize(1500, 900)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    tool = c.tool
    doc = App.newDocument("Plate")
    base = Part.makeBox(80, 50, 12)
    for x, y, d in ((10, 15, 6), (13, 30, 6), (16, 40, 5), (50, 35, 8)):
        base = base.cut(Part.makeCylinder(d / 2, 12, V(x, y, 0)))
    plate = doc.addObject("Part::Feature", "Plate")
    plate.Shape = base
    doc.recompute()
    Gui.Selection.addSelection(plate)
    Gui.runCommand("FeatureFlow_Drawing")
    yield 2500
    noicon = [b.command for b in c.ribbon.stack.currentWidget().findChildren(QtWidgets.QToolButton)
              if getattr(b, "command", "").startswith("FeatureFlow_") and not os.path.exists(
                  os.path.join(os.path.dirname(drawing.__file__), "resources/modern/Dark",
                               b.command + ".svg"))]
    check("own icons", not noicon, noicon)
    page = drawing.active_page()
    view = next(v for v in drawing.all_views(page) if (v.Direction - V(0, 0, 1)).Length < 1e-6)
    scale = view.getScale()
    half = (40 * scale, 25 * scale)

    def sight():
        return drawdims.Sight(view)

    def edge(x=None, y=None):
        """The straight edge at this x or y of the part."""
        s = sight()
        for name, e in s.edges:
            if e.Curve.TypeId == "Part::GeomLine":
                a, b = s.ends(name)
                axis, at = (0, x - 40) if x is not None else (1, y - 25)
                if abs(a[axis] - at) < .01 and abs(b[axis] - at) < .01:
                    return name

    def hole(x, y):
        return next(n for n, at, _r in sight().rounds()
                    if abs(at[0] - x + 40) < .01 and abs(at[1] - y + 25) < .01)

    def click(*names):
        for name in names:
            Gui.Selection.addSelection(doc.Name, view.Name, name)
        yield 250

    def found(**wanted):
        return [d for d in drawdims.dimensions(page) if d.References2D[0][0] == view and all(
            drawlayout.look(d).get(k) == v for k, v in wanted.items())]

    def values(dims):
        return sorted(round(d.getRawValue(), 2) for d in dims)

    def lines():
        return {getattr(v, drawlayout.LINES): v for v in page.Views
                if drawlayout.LINES in v.PropertiesList}

    def pieces(dim):
        return sum(v.Symbol.count("<path") for k, v in lines().items()
                   if k.startswith(dim.Name + ":"))

    def settle():
        for _i in range(4):
            yield 400
            c.keeper.tick(False)

    # ordinates: the edge first, by the bar, then one after the other
    yield from click(edge(x=0))
    yield 200
    check("bar offers the tool", "ordinate" in c.relation_bar.add_buttons)
    c.relation_bar.add_buttons["ordinate"].click()
    yield 300
    check("tool is running", tool.running() and tool.hint.isVisible() and tool.text, tool.text)
    undo = doc.UndoCount
    for name in (hole(10, 15), hole(13, 30), hole(16, 40), hole(50, 35), edge(x=80)):
        yield from click(name)
    ordinates = found(ordinate=0)
    check("ordinates along x", values(ordinates) == [0, 10, 13, 16, 50, 80], values(ordinates))
    check("nothing left open", App.getActiveTransaction() is None)
    check("one undo step for each click", doc.UndoCount - undo == 5, doc.UndoCount - undo)
    check("selection is free for the next", not Gui.Selection.getSelection())
    check("bar stays away", not c.relation_bar.isVisible())
    yield from click(hole(10, 15))
    check("not twice", len(found(ordinate=0)) == 6 and tool.text == catalog.tr(
        "This dimension is already there."), tool.text)
    yield from click(edge(y=0))
    check("a level edge does not fit", len(found()) == 6)
    check("nothing left open by it", App.getActiveTransaction() is None)
    QtTest.QTest.keyClick(drawing.page_widget(), Qt.Key_Escape)
    yield 200
    check("Esc ends the tool", not tool.running() and not tool.hint.isVisible())
    by_value = {round(d.getRawValue()): d for d in found(ordinate=0)}
    check("zero is shown", by_value[0].Arbitrary and by_value[0].FormatSpec == "0")
    check("numbers in one line", len({round(d.Y.Value, 2) for d in by_value.values()}) == 1)
    xs = [by_value[v].X.Value for v in sorted(by_value)]
    check("close numbers move apart", all(b - a > 4.5 for a, b in zip(xs, xs[1:])), xs)
    check("others stay straight", abs(by_value[50].X.Value - 10 * scale) < .01
          and drawlayout.has_jog(by_value[10]) and not drawlayout.has_jog(by_value[50]))
    check("one line each", len(lines()) == 6 and all(pieces(d) == 1 for d in by_value.values()))

    def path(dim):
        text = lines()[dim.Name + ":0"].Symbol
        return len(re.search(r'd="M([^"]+)"', text).group(1).split("L"))

    check("jog is drawn", path(by_value[10]) == 4 and path(by_value[50]) == 2)
    shot("dims_ordinate")
    by_value[50].X = by_value[50].X.Value + 8  # as if dragged
    yield from settle()
    check("a dragged number gets a jog and stays", path(by_value[50]) == 4
          and abs(by_value[50].X.Value - 10 * scale - 8) < .01,
          (path(by_value[50]), by_value[50].X.Value, App.getActiveTransaction(), c.keeper._stale))

    # the model changes: numbers and lines follow
    moved = Part.makeBox(80, 50, 12)
    for x, y, d in ((10, 15, 6), (13, 30, 6), (16, 40, 5), (55, 35, 8)):
        moved = moved.cut(Part.makeCylinder(d / 2, 12, V(x, y, 0)))
    before = lines()[by_value[50].Name + ":0"].X.Value
    plate.Shape = moved
    doc.recompute()
    yield 1500
    yield from settle()
    check("line follows the model", round(by_value[50].getRawValue()) == 55 and abs(
        lines()[by_value[50].Name + ":0"].X.Value - before - 5 * scale) < .1,
          (by_value[50].getRawValue(), before, lines()[by_value[50].Name + ":0"].X.Value))
    plate.Shape = base
    doc.recompute()
    yield 1500
    yield from settle()

    # parallel dimensions from an edge
    for d in found():
        drawdims.remove(page, d.Name)
    check("lines go with their dimensions", not lines(), list(lines()))
    Gui.runCommand("FeatureFlow_Baseline")
    yield 200
    check("asks for the edge", tool.running() and tool.kind == "baseline")
    yield from click(edge(x=0))
    for name in (edge(x=80), hole(50, 35), hole(10, 15)):  # long ones first
        yield from click(name)
    tool.stop()
    level = {round(d.getRawValue()): abs(drawlayout._line_level(d, 0)) - half[1] for d in found()}
    check("10 mm, then 7 mm each, short ones inside", {k: round(v, 2) for k, v in level.items()}
          == {10: 10, 50: 17, 80: 24}, level)
    yield from settle()
    real = {round(d.getRawValue()): abs(d.getArrowPositions()[0].y) * scale - half[1]
            for d in found()}
    check("FreeCAD draws them there", all(abs(real[k] - level[k]) < .2 for k in level), real)
    long = next(d for d in found() if round(d.getRawValue()) == 80)
    long.Y = long.Y.Value - 20
    yield from settle()
    moved_to = long.Y.Value
    middle = next(d for d in found() if round(d.getRawValue()) == 50)
    drawdims.remove(page, middle.Name)
    yield from settle()
    check("moved by hand stays", long.Y.Value == moved_to)
    Gui.runCommand("FeatureFlow_ArrangeDimensions")
    yield 500
    check("arrange takes it back", abs(abs(drawlayout._line_level(long, 0)) - half[1] - 17) < .01)
    doc.undo()
    check("and can be undone", abs(long.Y.Value - moved_to) < .01, (long.Y.Value, moved_to))
    doc.redo()
    yield from settle()

    # a zero point measures both ways; crossing lines
    corner = sight().vertex((-40, -25))
    tool.start("baseline", [drawdims.Entity(view.Name, corner, "point")])
    yield from click(hole(16, 40))  # sets the side
    yield from click(hole(50, 35))
    tool.stop()
    both = sorted((d.Type, round(d.getRawValue())) for d in found())
    check("a corner measures both ways", ("DistanceX", 50) in both and ("DistanceY", 35) in both, both)
    yield from settle()
    tool.start("ordinate", [drawdims.Entity(view.Name, edge(x=0), "line")])
    yield from click(hole(13, 30))
    tool.stop()
    yield from settle()
    crossing = next(d for d in found(ordinate=0) if d.getRawValue() > 1)
    others = drawlayout._others(page, view)
    for d in found():
        x, y = drawlayout.position(view)
        a = drawlayout._label(d)
        a = a[0] + x, a[1] + y, a[2] + x, a[3] + y
        check("clear of other views", not any(
            a[0] < o[2] and a[2] > o[0] and a[1] < o[3] and a[3] > o[1] for o in others), a)
    crossing.Y = -half[1] - 40  # across the line of the 80
    yield from settle()
    check("lines are whole at first", pieces(crossing) == 1, pieces(crossing))
    shot("dims_whole")

    # right click on it
    widget = drawing.page_widget()

    def right_click(x, y):
        at = widget.mapFromScene(QtCore.QPointF(x * 10, -y * 10))
        event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Mouse, at,
                                        widget.viewport().mapToGlobal(at))
        return c.right_click.eventFilter(widget.viewport(), event)

    symbol = lines()[crossing.Name + ":0"]
    c.right_click.shown = None
    check("menu on a line", right_click(symbol.X.Value, symbol.Y.Value + 1)
          and c.right_click.shown is not None)
    actions = {a.text(): a for a in c.right_click.shown.actions() if a.text()}
    check("menu entries", len(actions) == 3, list(actions))
    c.right_click.shown.close()
    actions[catalog.tr("Interrupt lines at crossings")].trigger()
    yield 800
    check("interrupted at crossings", pieces(crossing) > 1, pieces(crossing))
    check("FreeCAD's menu elsewhere", not right_click(5, 5))
    Gui.runCommand("FeatureFlow_InterruptLines")
    yield 800
    normal = [d for d in found() if drawlayout.look(d).get("ordinate") is None]
    check("for all", all(d.ViewObject.RenderingExtent == "Confined" for d in normal)
          and all(drawlayout.look(d).get("gap") for d in found()))
    shot("dims_interrupted")
    count = len(lines())
    path_ = os.path.join(OUT, "plate.FCStd")
    doc.saveCopy(path_)
    Gui.runCommand("FeatureFlow_InterruptLines")
    yield 800
    check("and back", all(d.ViewObject.RenderingExtent == "Normal" for d in normal)
          and pieces(crossing) == 1)

    # one dimension alone gives way with its dimension line too, also turned ones
    tall = next(d for d in normal if d.Type == "DistanceY" and round(d.getRawValue()) == 40)
    beside, tall.X = tall.X.Value, 0
    doc.recompute()
    drawlayout.interrupt(page, [tall], True)
    yield from settle()
    drawn = lines().get(tall.Name + ":line")
    check("dimension line is interrupted", drawn is not None
          and tall.ViewObject.RenderingExtent == "None"
          and drawn.Symbol.count('stroke="none"') == 2, drawn and drawn.Symbol)
    turned = [child.rotation() for item in widget.scene().items() if item.data(1) == tall.Name
              for child in item.childItems() if isinstance(child, QtWidgets.QGraphicsObject)]
    check("its number still stands upright", -90 in turned, turned)
    shot("dims_line")
    dxf = os.path.join(OUT, "plate.dxf")
    from freecad.FeatureFlow import drawdxf
    drawdxf.write(page, dxf)
    items = drawdxf._read(dxf)
    section, kinds = "", {}
    for item in items:
        section = drawdxf._value(item, 2) if item[0][1] == "SECTION" else section
        if section == "ENTITIES":
            kinds.setdefault(drawdxf._value(item, 8), []).append(item[0][1])
    plain = next(d for d in normal if d != tall)
    check("DXF has the interrupted line", "DIMENSION" not in kinds[tall.Name]
          and kinds[tall.Name].count("SOLID") == 2 and kinds[tall.Name].count("TEXT") == 1
          and kinds[tall.Name].count("LINE") >= 4, kinds[tall.Name])
    check("DXF has ordinates", set(kinds[crossing.Name]) == {"LINE", "TEXT"}, kinds[crossing.Name])
    check("other dimensions stay dimensions", kinds[plain.Name] == ["DIMENSION"])
    handles = [v for i in items for c, v in i if c == 5 and i[0][1] != "SECTION" and v.strip()]
    check("DXF handles are unique", len(handles) == len(set(handles)))
    drawlayout.interrupt(page, [tall], False)
    tall.X = beside
    doc.recompute()
    yield from settle()
    check("dimension line is FreeCAD's again", tall.Name + ":line" not in lines()
          and tall.ViewObject.RenderingExtent == "Normal")

    # jog by the menu, a click on a drawn line, opening again
    c.right_click.shown = None
    drawlayout.jog(page, crossing, True)
    check("jog on", drawlayout.has_jog(crossing) and path(crossing) == 4)
    drawlayout.jog(page, crossing, False)
    check("jog off", not drawlayout.has_jog(crossing) and path(crossing) == 2)
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(lines()[crossing.Name + ":0"])
    yield 400
    check("a drawn line stands for its dimension", Gui.Selection.getSelection() == [crossing],
          [o.Name for o in Gui.Selection.getSelection()])
    Gui.Selection.clearSelection()
    again = App.openDocument(path_)
    next(o for o in again.Objects if o.TypeId == "TechDraw::DrawPage").ViewObject.show()
    yield 2500
    page = drawing.active_page()
    yield from settle()
    check("the same after opening", page.Document == again and len(lines()) == count,
          (len(lines()), count))

    # leaving the workbench ends the tool, the lines stay
    c.tool.start("ordinate")
    Gui.activateWorkbench("PartDesignWorkbench")
    yield 800
    check("tool ends with the workbench", not tool.running() and len(lines()) == count)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 600


def _no_photos():
    """Without a window there are no pictures: the places come from the model."""
    from freecad.FeatureFlow import cell
    from freecad.FeatureFlow.solver import sequence

    def photo(self, view, camera, time, item, height):
        self.photos.append({"camera": camera, "time": time, "item": item,
                            "moment": (camera, time, item, height),
                            "image": QtGui.QImage(64, 54, QtGui.QImage.Format_RGB32),
                            "corners": None, "place": None})
        return sequence.spot(self.cell.pose(item, time))

    if HIDDEN:
        cell.Run._photo = photo


def _add_part(panel, kind):
    """A standard part where the dialog would suggest it."""
    from freecad.FeatureFlow import cellparts, cellplan

    doc = App.ActiveDocument
    sizes, place = cellplan.fitting(panel.owner(), kind, doc)
    obj = cellparts.add(doc, kind, sizes)
    obj.Placement = place
    panel.refresh()
    return obj


def _stacking(panel):
    """What the guide says: two belts with sensors and cameras, and the steps to stack two parts."""
    from freecad.FeatureFlow import cellplan

    made = [_add_part(panel, kind) for kind in (
        "belt", "part", "light", "camera", "belt", "carrier", "light", "camera")]
    steps = panel.cell.steps
    steps.add("belt", belt=made[4].Name, until=made[6].Name)
    steps.add("repeat")
    for kind in ("belt", "photo", "pick", "photo", "place"):
        steps.add(kind)
    assert cellplan.standard(App.ActiveDocument, "belt") == [made[0], made[4]]
    return dict(zip(("belt_in", "part", "light_in", "camera_in", "belt_out", "carrier", "light_out",
                     "camera_out"), made))


def _run_cell(panel, rounds):
    """Runs the sequence and looks for collisions."""
    card = panel.cell
    card.count.setValue(rounds)
    panel.start()
    for _i in range(900):
        if card.run is None or card.run.record is not None or card.run.error:
            break
        yield 30
    for _i in range(1500):
        if card._clash is None:
            break
        yield 30


def _check_run(panel, name, offset=.1):
    """A run is good: parts lie where they belong, nothing hit, seen with a free view."""
    import numpy as np

    run = panel.cell.run
    check(f"{name}: run without a fault", run is not None and run.record is not None,
          (panel.cell._told, run.error if run else None))
    if run is None or run.record is None:
        return False
    rows = run.cell.rows
    check(f"{name}: parts lie where they belong", max(
        np.hypot(*r["off"][:2]) for r in rows) < offset and max(
            abs(math.degrees(r["off"][2])) for r in rows) < .05, [r["off"] for r in rows])
    check(f"{name}: nothing hits anything", run.hits == [], run.hits and [h[:3] for h in run.hits])
    free = []
    for p in run.photos:
        held = run.cell.held(p["time"])
        load = (run.cell.items[held[0]].thing, held[1]) if held else (None, None)
        free.append(run.help.clear(p["camera"], run.cell.arm.at(p["time"])[0], *load) and all(
            float(run.cell.belts[b].rate(p["time"])) == 0
            for b in run.cameras[p["camera"]]["belts"]))
    check(f"{name}: robot out of all pictures, belts stand", all(free), free)
    return True


def vision_steps():
    """Image processing from building blocks, on pictures whose answer is known."""
    import numpy as np

    from freecad.FeatureFlow import cellvision
    from freecad.FeatureFlow.solver import vision

    yield 100

    def picture(angle, holes=(), bright=200., dark=40., noise=1.5):
        y, x = np.mgrid[0:1024, 0:1224]
        sum_, c, s = np.zeros(x.shape), math.cos(angle), math.sin(angle)
        for i in range(4):
            for j in range(4):
                a, b = x + (i + .5) / 4 - 620.3, y + (j + .5) / 4 - 505.7
                u, v = c * a + s * b, c * b - s * a
                body = (abs(u) < 325) & (abs(v) < 155)
                for p, q, r in holes:
                    body &= (u - p) ** 2 + (v - q) ** 2 > r * r
                sum_ += body
        gray = dark + (bright - dark) * sum_ / 16
        return np.clip(np.round(gray + np.random.default_rng(1).normal(0, noise, x.shape)), 0, 255)

    def known(gray):
        return {"gray": gray, "scale": 2., "size": (650., 310.), "part": (325., 155.),
                "place": lambda p: np.column_stack([p / 2, 0 * p[:, 0]])}

    def off(out, angle):
        now, _new, lost = out[-1]
        if lost is not None:
            return lost.args
        x, y, turn = now["found"]
        return (math.hypot(2 * x - 620.3, 2 * y - 505.7),
                abs((turn - angle + math.pi / 2) % math.pi - math.pi / 2) * 325)

    def good(found, most):
        return not isinstance(found[0], str) and max(found) < most

    usual, block = cellvision.usual(), cellvision.block
    for angle in (0., .02, .785, -1.3):
        for holes in ((), ((0, 0, 45),), ((200, -30, 55), (-150, 60, 25))):
            found = off(cellvision.work(known(picture(angle, holes)), usual), angle)
            # Level edges: the drawn picture itself is only good to a quarter of a pixel.
            check(f"usual steps {angle} {len(holes)} holes", good(found, .1 if angle else .25), found)
    gray = picture(.4, ((100, 20, 40),))
    others = [block("crop"), block("smooth"), block("stretch"), block("part"), block("clean"),
              block("holes"), block("choose")]
    found = off(cellvision.work(known(gray), others + usual[3:]), .4)
    check("all other steps lead there, too", good(found, .1), found)
    found = off(cellvision.work(known(gray), others + [block("middle"), block("measure")]), .4)
    check("the quick position is good to a pixel", good(found, 1.5), found)
    weak = picture(.4, (), 50., 44., .5)
    check("weak contrast: says so", cellvision.work(known(weak), usual)[-1][2] is not None)
    helped = [block("stretch"), *usual]
    found = off(cellvision.work(known(weak), helped), .4)
    check("and more contrast helps", good(found, .5), found)
    for steps, reason in (([], "empty"), (usual[:-1], "unfinished"), (usual[3:], "needs_body"),
                          (usual[1:], "needs_bodies"), (usual[:3] + usual[4:], "needs_points")):
        lost = cellvision.work(known(gray), steps)[-1][2]
        check(f"says what is missing: {reason}", lost is not None and lost.args[0] == reason
              and cellvision.why(lost), lost and lost.args)
    lost = cellvision.work(dict(known(gray), part=(300., 155.)), usual)[-1][2]
    check("another size is not the part", lost is not None and lost.args[0] == "measure")
    for kind, (_title, _about, rows) in cellvision.BLOCKS.items():
        check(f"block {kind} is whole", kind in vision.DO and all(
            len(r) == 6 or len(r) == 4 and isinstance(r[3], bool) or isinstance(r[3], str)
            for r in rows))


def cell_steps():
    """The sequence of the guide: two parts on each carrier. Log, video, image processing."""
    import csv

    import numpy as np

    from freecad.FeatureFlow import cell, cellparts, cellvision, controller, robot, video
    from freecad.FeatureFlow.solver import sequence

    belt = sequence.Belt(400.)
    signal, still = belt.run(1., 300.)
    check("belt: signal where the part is", abs(float(belt.travel(signal)) - 300) < 1e-6)
    check("belt: runs on a little", 0 < float(belt.travel(still)) - 300 - 40 < 6,
          float(belt.travel(still)))
    times = np.linspace(0, 3, 3001)
    check("belt: speed fits the way", np.abs(np.gradient(
        belt.travel(times), times) - belt.rate(times)).max() < 2)

    mw = Gui.getMainWindow()
    mw.resize(1600, 1000)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    c.ribbon.show_tab("robot")
    yield 300
    panel, card = c.robots(), c.robots().cell
    doc = App.newDocument("Cell")
    panel.refresh()
    panel.create("scara")
    owner = panel.owner()
    yield 300
    if not HIDDEN:
        way = Gui.ActiveDocument.ActiveView.getViewDirection()
        check("seen from the side and above", -.9 < way.z < -.3, way)
    check("a robot alone has a program", panel.program_card.isVisible() and not card.card.isVisible())
    found = _stacking(panel)
    yield 300
    check("with belts it has a sequence", card.card.isVisible() and card.belts.card.isVisible()
          and not panel.program_card.isVisible())
    check("steps suit each other", not card.steps.bad and not card.belts.wrong
          and card.button.isEnabled(), (card.steps.bad, card.belts.wrong))
    check("the right belts, cameras and sensors", [
        s.get("belt") or s.get("camera") or s.get("at") for s in card.steps.steps] == [
            found["belt_out"].Name, None, found["belt_in"].Name, found["camera_in"].Name,
            found["camera_in"].Name, found["camera_out"].Name, found["camera_out"].Name, None])
    cell.view_all()
    yield 200
    shot("cell_start")
    for kind in cellparts.KINDS:
        part = cellparts.add(doc, kind, place=(0, 3000, 0))
        check(f"standard part {kind}", part.Shape.isValid() and cellparts.data(part)["kind"] == kind)
        doc.removeObject(part.Name)
    _no_photos()
    before = {o.Name: App.Placement(o.Placement) for o in doc.Objects if hasattr(o, "Placement")}
    count = len(doc.Objects)
    path_ = os.path.join(OUT, "cell.FCStd")
    doc.saveAs(path_)
    yield from _run_cell(panel, 3)
    run = card.run
    if not _check_run(panel, "stacking"):
        return
    rows = run.cell.rows
    check("two parts on each carrier", [r["level"] for r in rows] == [1, 2] * 3)
    lies = [sequence.spot(run.cell.pose(r["item"], r["photo"])) for r in rows]
    seen = [np.hypot(*(r["seen"][:2] - at[:2])) for r, at in zip(rows, lies)]
    check("camera 1 finds the place", max(seen) < .1, seen)
    turned = [abs(math.degrees(sequence.half(r["seen"][2] - a[2]))) for r, a in zip(rows, lies)]
    check("and the angle", max(turned) < .05 and np.ptp([a[2] for a in lies]) > .5, turned)
    end = run.record["times"][-1]
    for k in (1, 3, 5):
        one, two = (run.cell.pose(rows[i]["item"], end) for i in (k - 1, k))
        check(f"stack {k // 2}: one thickness apart", abs(two[2, 3] - one[2, 3] - 10) < 1e-6)
    events = run.cell.events
    for name in ("in", "out"):
        on = [t for t, what, n in events if what == "light" and n == found["light_" + name].Name]
        rest = [t for t, what, n in events if what == "belt_off" and n == found["belt_" + name].Name]
        check(f"belt {name} stops after the signal", on and len(on) == len(rest) and all(
            0 < b - a < .4 for a, b in zip(on, rest)), (on, rest))
    limit = robot.chain(owner).speed
    check("no axis too fast", (np.abs(run.record["rates"]) <= limit * 1.01).all())
    folder = cell.log_folder(owner)
    names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
    check("log is beside the document", len(names) == 3, names)
    for name in names:
        with open(os.path.join(folder, name), encoding="utf-8-sig") as file:
            text = file.read()
        table = list(csv.reader(text.splitlines(), delimiter=";" if ";" in text else ","))
        check(f"{name}: all rows are whole", len({len(r) for r in table}) == 1 and len(table) > 6,
              (len(table), {len(r) for r in table}))
    card._clock.stop()
    for share in (.15, .5, .95):
        card.show_moment(int(share * len(run.record["times"])))
        panel.refresh()
        yield 100
        shot(f"cell_{int(share * 100)}")
    check("the step at work is bold", sum(card.steps.list.item(n).font().bold()
                                          for n in range(card.steps.list.count())) == 1)
    check("a run leaves nothing in the document", len(doc.Objects) == count)

    # Videos, with ffmpeg and with the writer that needs no other program.
    if not HIDDEN:
        card.pace.setCurrentIndex(4)
        encoder, converter = video.encoder, video._converter
        for name, tool in (("system", encoder), ("own", lambda: None)):
            video.encoder, video._converter = tool, converter if name == "system" else tool
            card.film(os.path.join(OUT, name + ".mp4"), video.SIZES[0])
            for _i in range(3000):
                if card._film is None:
                    break
                yield 20
            check(f"video {name}", card._saved and os.path.getsize(card._saved) > 50000,
                  (card._saved, card._told))
        video.encoder, video._converter = encoder, converter
    card.hold()
    panel.go_home()
    yield 200
    check("afterwards all is where it was", card.run is None and all(
        doc.getObject(n).Placement.isSame(p, 1e-6) for n, p in before.items()
        if n not in {x for l in robot.data(owner)["links"] for x in l}))

    # The window for the image processing.
    if not HIDDEN:
        window = card.open_vision()
        yield 300
        for number, name in enumerate((found["camera_in"].Name, found["camera_out"].Name)):
            window.look(name)
            for loaded in ((False, True) if number else (False,)):
                window.loaded.setChecked(loaded)
                for anyhow in (False, True):
                    window.shoot(anyhow)
                    last, _new, lost = window.states[-1] if window.states else ({}, {}, True)
                    off = sequence.beside(last["found"], window._truth) if lost is None else None
                    check(f"photo of camera {number + 1}, {loaded}, {anyhow}", lost is None
                          and np.hypot(*off[:2]) < .1, window._told or off)
            for row in range(window.list.count()):
                window.list.setCurrentRow(row)
                check(f"step {row + 1} says what it does", window.result.text()
                      and window.about.text())
                if number == 0:
                    yield 50
                    window.grab().save(os.path.join(OUT, f"vision_{row + 1}.png"))
        window.look(found["camera_in"].Name)
        window.row = 0
        window.insert("smooth")
        window.shift(-1)
        window._set("radius", 4)
        check("steps can be put together", [s["kind"] for s in window.steps][:2] == [
            "smooth", "even"] and window.states[-1][2] is None)
        window.close()
        yield 200
        check("and are kept", cell.vision(owner, found["camera_in"].Name)[0] == {
            "kind": "smooth", "radius": 4} and cell.vision(
                owner, found["camera_out"].Name) == cellvision.usual())

    # Other sizes, and what goes wrong is said.
    from freecad.FeatureFlow import cellplan

    steps = card.steps
    steps.row = 1
    steps.set("times", 3)
    cellplan.set_belt(owner, found["belt_in"], turn=20.)
    cell.change(owner, {"slip": .5})
    cellparts._keep(found["part"], "part", {"length": 160., "width": 80., "height": 15.})
    panel.refresh()
    yield from _run_cell(panel, 1)
    if _check_run(panel, "other sizes", 1.6):
        check("three in a stack", [r["level"] for r in card.run.cell.rows] == [1, 2, 3])
        slipped = max(np.hypot(*r["off"][:2]) for r in card.run.cell.rows)
        check("slipping shows", .1 < slipped < 1.6, slipped)
    panel._leave_run()
    check("says which number makes stacks higher", cell.amount(card.steps.steps, cellplan.measure(
        owner)[0]) == (3, 1) and " 2," in card.amount.text(), card.amount.text())
    steps.set("times", 30)
    yield from _run_cell(panel, 1)
    done = len(card.run.cell.rows) if card.run else 0
    check("a stack that is too high is told as such", done > 4 and card.run.error and str(
        done) in card.run.error and "high" in card.run.error, card.run and card.run.error)
    panel._leave_run()
    steps.row = 1  # the step that failed was chosen
    steps.set("times", 3)
    post = cellparts.add(doc, "light", {"height": 400.}, (400, 0, 0), "Post")
    panel.refresh()
    check("a sensor without a belt is told", post.Name in card.belts.wrong)
    yield from _run_cell(panel, 1)
    hits = card.run.hits if card.run else None
    check("a post in the way is told", hits and any("Post" in h[1:3] for h in hits)
          and "Post" in card.hit_note.text(), hits and [h[:3] for h in hits])
    if hits:
        card._show_hit("0")
        yield 100
        shot("cell_hit")
    panel._leave_run()
    doc.removeObject(post.Name)

    doc.saveAs(path_)
    App.closeDocument(doc.Name)
    yield 300
    doc = App.openDocument(path_)
    yield 900
    panel.refresh()
    yield 300
    yield from _run_cell(panel, 1)
    _check_run(panel, "after opening", 1.6)


def form_steps():
    """Parts of any form: shafts, bent and cut sheet metal, round ones, and where they come to lie."""
    import Part

    import numpy as np

    from freecad.FeatureFlow import cell, cellparts, cellplan, controller, robot
    from freecad.FeatureFlow.solver import forms, sequence, vision

    V, box, rod = App.Vector, Part.makeBox, Part.makeCylinder
    shaft = rod(10, 160, V(-80, 0, 10), V(1, 0, 0))
    stepped = rod(8, 100, V(-80, 0, 12), V(1, 0, 0)).fuse(rod(12, 60, V(20, 0, 12), V(1, 0, 0)))
    cut = box(150, 40, 2, V(-75, -50, 0)).fuse(box(40, 60, 2, V(-75, -10, 0))).removeSplitter()
    bent = box(120, 80, 2, V(-60, -40, 0)).fuse(box(2, 80, 40, V(-60, -40, 0))).removeSplitter()
    ring = rod(50, 8).cut(rod(30, 8))
    bored = box(160, 90, 3, V(-80, -45, 0)).cut(rod(9, 3, V(-55, 20, 0)))
    triangle = Part.Face(Part.makePolygon([V(), V(80, 0, 0), V(40, 69.282, 0), V()])).extrude(V(0, 0, 5))

    def form(shape, **fine):
        points, triangles = shape.tessellate(.1)
        return forms.Form([tuple(p) for p in points], triangles, **fine)

    made = {name: form(shape) for name, shape in (
        ("shaft", shaft), ("stepped", stepped), ("cut", cut), ("bent", bent), ("ring", ring),
        ("bored", bored), ("triangle", triangle), ("plate", box(230, 110, 10, V(-115, -55, 0))),
        ("square", box(80, 80, 5)), ("thick", rod(20, 160, V(-80, 0, 20), V(1, 0, 0))))}
    turns = {"shaft": 2, "stepped": 1, "cut": 1, "bent": 1, "ring": 0, "bored": 1, "triangle": 3,
             "plate": 2, "square": 4, "thick": 2}
    check("after which turn each looks the same", {n: f.turns for n, f in made.items()} == turns,
          {n: f.turns for n, f in made.items()})
    check("only the plate is a plain rectangle", [n for n, f in made.items() if f.plain] == ["plate"])
    hold = {n: f.grip(25., 50.) for n, f in made.items()}
    check("fingers beside the shafts, on the sheets", hold["shaft"][4] and hold["stepped"][4]
          and not hold["cut"][4] and not hold["bent"][4], hold)
    check("a ring is held where there is material", 30 < np.hypot(*hold["ring"][:2]) < 50, hold["ring"])
    check("the plate in its middle", np.allclose(hold["plate"][:3], (0, 0, 10)), hold["plate"])
    check("too thick for the fingers, unless they stand further apart", hold["thick"] is None
          and made["thick"].grip(45., 50.)[4], hold["thick"])

    # A shaft in a V groove with 90 degrees: its axis is 1.414 times its radius above the bottom.
    block = box(200, 60, 30, V(-100, -30, 0)).cut(Part.Face(Part.makePolygon([
        V(-100, -11, 30), V(-100, 11, 30), V(-100, 0, 19), V(-100, -11, 30)])).extrude(V(200, 0, 0)))
    high = made["shaft"].rests_on(sequence.flat(30, 20, 0, .4), form(block), sequence.flat(
        30, 20, 5, .4))
    check("a shaft lies in a groove", abs(high - (5 + 19 + 10 * math.sqrt(2) - 10)) < .05, high)
    yield 50

    # Pictures with a known answer, from 800 mm above.
    eye, f = np.array([0., 0., 800.]), 2000.

    def seen(thing, place, noise=1.5):
        y, x = np.mgrid[0:1024, 0:1224]
        out = np.zeros(x.shape)
        top = float(thing.high[2])
        for i in (.25, .75):
            for j in (.25, .75):
                a, b = (x + i - 612) / f * (800 - top), -(y + j - 512) / f * (800 - top)
                c, s = math.cos(place[2]), math.sin(place[2])
                u, v = a - place[0], b - place[1]
                out += np.isfinite(thing.height(c * u + s * v, c * v - s * u))
        gray = 48 + 110 * out / 4
        return np.clip(gray + np.random.default_rng(1).normal(0, noise, x.shape), 0, 255)

    def project(p):
        deep = 800 - p[:, 2]
        return np.column_stack([612 + p[:, 0] / deep * f, 512 - p[:, 1] / deep * f])

    def found(thing, gray):
        top = float(thing.high[2])
        known = {"gray": gray, "form": thing, "base": 0., "eye": eye, "project": project, "place":
                 lambda p: np.column_stack([(p[:, 0] - 612) / f * (800 - top),
                                            (512 - p[:, 1]) / f * (800 - top), 0 * p[:, 0] + top])}
        from freecad.FeatureFlow import cellvision

        return vision.work(known, cellvision.usual(True))[-1]

    for name in ("cut", "bored", "ring", "triangle", "plate"):
        worst, sharp = [0., 0.], forms.Form(made[name].points, made[name].triangles, cells=1500)
        for place in ((31.3, -12.7, .4), (-20.2, 14.9, 2.9), (5.5, 8.1, -1.8)):
            now, _new, lost = found(made[name], seen(sharp, place))
            if lost is not None:
                worst = [lost.args]
                break
            off = sequence.beside(now["found"], place, made[name].turns)
            middle = made[name].middle  # a triangle is not in the middle of its frame here
            if np.linalg.norm(middle) > .01:
                at = [sequence.flat(*p[:2], 0, p[2]) @ [*middle, 0, 1] for p in (now["found"], place)]
                off[:2] = (at[0] - at[1])[:2]
            worst = [max(worst[0], math.hypot(*off[:2])), max(worst[1], abs(math.degrees(off[2])))]
        check(f"{name}: found by its outline", len(worst) == 2 and worst[0] < .15 and worst[1] < .1,
              worst)
        yield 10
    _now, _new, lost = found(made["cut"], seen(made["bored"], (0., 0., 0.)))
    check("another part is not taken for it", lost is not None)

    if HIDDEN:  # the rest needs pictures of the 3D view
        return
    mw = Gui.getMainWindow()
    mw.resize(1600, 1000)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    c.ribbon.show_tab("robot")
    yield 200
    panel = c.robots()
    corners = box(160, 90, 10, V(-80, -45, 0)).cut(rod(15, 10))
    for x, y in ((-62, 27), (62, 27), (-62, -27)):
        corners = corners.cut(rod(6, 10, V(x, y, 0)))
    for name, kind, shape in (("stepped", "scara", stepped), ("bent", "six", bent), ("cut", "five", cut),
                              ("corners", "six", corners)):
        doc = App.newDocument("Form_" + name)
        panel.refresh()
        panel.create(kind)
        belt = _add_part(panel, "belt")
        own = doc.addObject("Part::Feature", "Own")
        own.Shape = shape
        own.ViewObject.ShapeColor = (.75, .77, .8)
        own.Placement.Base = belt.Placement.Base + V(-60, 0, cellparts.sizes(belt)["height"])
        doc.recompute()
        for part in ("light", "camera", "belt", "carrier", "light", "camera"):
            _add_part(panel, part)
        steps, other = panel.cell.steps, cellplan.standard(doc, "belt")[1]
        steps.add("belt", belt=other.Name, until=cellplan.lights_of(other)[0].Name)
        if name == "corners":  # its openings go on in the parts below
            steps.add("repeat", times=6)
        for part in ("belt", "photo", "pick", "photo", "place"):
            steps.add(part)
        check(f"{name}: nothing is wrong", not steps.bad and not panel.cell.belts.wrong,
              (steps.bad, panel.cell.belts.wrong))
        check(f"{name}: the steps for any outline", [s["kind"] for s in cell.vision(
            panel.owner(), cellplan.standard(doc, "camera")[0].Name)] == ["on", "match", "fit"])
        yield from _run_cell(panel, 1 if name == "corners" else 2)
        if _check_run(panel, name, .25) and name == "corners":
            check("six in a stack", [r["level"] for r in panel.cell.run.cell.rows] == [1, 2, 3, 4, 5, 6])
        panel._leave_run()
        if name == "stepped":
            size = dict(robot.data(panel.owner())["sizes"], open=15.)
            robot.change(panel.owner(), size)
            panel.refresh()
            yield from _run_cell(panel, 1)
            check("fingers too close together are named", panel.cell.run is not None
                  and "Own" in (panel.cell.run.error or ""), panel.cell._told)
            panel._leave_run()
        App.closeDocument(doc.Name)
        yield 200


def owncell_steps():
    """Other sequences than stacking: patterns, fixed places, any arm, belts anywhere, own parts."""
    import Part

    import numpy as np

    from freecad.FeatureFlow import cell, cellparts, cellplan, controller, robot

    mw = Gui.getMainWindow()
    mw.resize(1600, 1000)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    c.ribbon.show_tab("robot")
    yield 200
    panel, V = c.robots(), App.Vector
    card = panel.cell
    steps = card.steps
    _no_photos()

    # One belt and a pallet on the floor: four places, two layers. No second belt, one camera.
    doc = App.newDocument("Pallet")
    panel.refresh()
    panel.create("six")
    owner = panel.owner()
    _add_part(panel, "belt")
    _add_part(panel, "part")
    _add_part(panel, "light")
    _add_part(panel, "camera")
    cellparts.add(doc, "carrier", {"length": 520., "width": 300., "height": 40.},
                  (480, -480, 0), "Pallet")
    panel.refresh()
    for kind in ("belt", "photo", "pick"):
        steps.add(kind)
    steps.add("place", at="", point=[480., -480., 0., 90.], nx=2, ny=2, dx=130., dy=250.)
    steps.set("turn", 90.)
    check("a pattern needs no second camera", not steps.bad, steps.bad)
    yield from _run_cell(panel, 8)
    if _check_run(panel, "pallet"):
        check("four places, then the next layer", [r["level"] for r in card.run.cell.rows] == [
            1] * 4 + [2] * 4, [r["level"] for r in card.run.cell.rows])
        end = card.run.record["times"][-1]
        spots = {tuple(np.round(card.run.cell.pose(r["item"], end)[:2, 3])) for r in (
            card.run.cell.rows)}
        check("beside one another", len({(round(x / 20), round(y / 20)) for x, y in spots}) == 4, spots)
        card.show_moment(len(card.run.record["times"]) - 2)
        cell.view_all()
        yield 200
        shot("own_pallet")
    panel._leave_run()

    # A way instead of a sensor, steps taught by hand, waiting.
    steps.row = 0
    steps.set("until", "")
    steps.set("way", 200.)
    check("a belt can run a way", "200" in steps.list.item(0).text(), steps.list.item(0).text())
    steps.row = len(steps.steps) - 1
    robot.put(owner, [a + 5 for a in robot.data(owner)["home"]])
    panel.teach("ptp")
    panel.teach("lin")
    panel.teach("wait")
    check("taught points are steps", [s["kind"] for s in steps.steps[-3:]] == [
        "move", "move", "wait"] and steps.steps[-2]["line"])
    steps.remove()
    steps.shift(-1)
    check("steps can be moved and removed", [s.get("line") for s in steps.steps[-2:]] == [
        True, False])
    doc.undo()
    panel.refresh()
    check("and that can be undone", [s.get("line") for s in cell.steps(owner)[-2:]] == [False, True])

    # What cannot work is said at the step.
    steps.row = None
    steps.add("pick")
    steps.add("pick")
    check("two picks in a row", len(steps.steps) - 1 in steps.bad and not card.button.isEnabled(),
          steps.bad)
    steps.remove()
    steps.remove()
    steps.row = next(n for n, s in enumerate(steps.steps) if s["kind"] == "photo")
    steps.remove()
    check("no photo before the pick", steps.bad and card.steps.trouble.text(), steps.bad)
    panel._leave_run()
    App.closeDocument(doc.Name)
    yield 300

    # The stacking of the guide with belts that stand elsewhere.
    doc = App.newDocument("Own")
    panel.refresh()
    panel.create("scara")
    owner = panel.owner()
    found = _stacking(panel)
    for keys, angle, y in ((("belt_out", "light_out", "camera_out", "carrier"), 25, -275),
                           (("belt_in", "light_in"), 180, 275)):
        turn = App.Placement(V(), App.Rotation(V(0, 0, 1), angle), V(300, y, 0))
        for key in keys:
            found[key].Placement = turn.multiply(found[key].Placement)
    doc.recompute()
    panel.refresh()
    yield from _run_cell(panel, 2)
    _check_run(panel, "moved belts")
    shot("own_moved")
    panel._leave_run()
    found["light_out"].Placement.Base = V(0, 900, 0)
    panel.refresh()
    check("says what does not fit", found["light_out"].Name in card.belts.wrong
          and 0 in steps.bad, (card.belts.wrong, steps.bad))
    yield 200
    shot("own_wrong")
    doc.removeObject(found["light_out"].Name)
    _add_part(panel, "light")
    steps.row = 0
    steps.set("belt", found["belt_in"].Name)
    steps.set("belt", found["belt_out"].Name)
    check("a new sensor is taken", not steps.bad, steps.bad)
    for key in ("belt_in", "light_in", "camera_in", "part"):
        found[key].Placement.Base += V(0, 2000, 0)
    panel.refresh()
    yield from _run_cell(panel, 1)
    check("out of reach is told at its step", card.run.error and "5" in card.run.error
          and card.steps.row == 4, (card._told, card.steps.row))
    panel._leave_run()
    App.closeDocument(doc.Name)
    yield 300

    # Arms with 5 and 6 axes, turned on a pedestal, and a workpiece with holes, drawn upright.
    for kind in ("six", "five"):
        doc = App.newDocument("Own" + kind)
        panel.refresh()
        panel.create(kind)
        owner = panel.owner()
        owner.Placement = App.Placement(V(500, -200, 100), App.Rotation(V(0, 0, 1), 40))
        found = _stacking(panel)
        body = doc.addObject("Part::Feature", "Plate")
        plate = Part.makeBox(90, 180, 20).cut(Part.makeCylinder(15, 20, V(45, 90, 0))).cut(
            Part.makeCylinder(8, 20, V(20, 30, 0)))
        body.Shape = plate
        body.ViewObject.ShapeColor = (.8, .5, .2)
        body.Placement = found["part"].Placement
        doc.removeObject(found["part"].Name)
        doc.recompute()
        cellplan.set_belt(owner, found["belt_in"], thing=body)
        panel.refresh()
        check(f"{kind}: the own part comes on the belt", cellplan.belt_data(
            owner, found["belt_in"])["thing"] == body and not steps.bad and not card.belts.wrong,
            (steps.bad, card.belts.wrong))
        yield from _run_cell(panel, 2)
        _check_run(panel, kind)
        if card.run and card.run.record:
            card.show_moment(len(card.run.record["times"]) // 2)
        cell.view_all()
        yield 200
        shot("own_" + kind)
        panel._leave_run()
        App.closeDocument(doc.Name)
        yield 300

    # A cell from version 0.25 becomes a list of steps.
    doc = App.newDocument("Older")
    panel.refresh()
    panel.create("scara")
    owner = panel.owner()
    found = _stacking(panel)
    cellplan.store(owner, {"roles": {k: o.Name for k, o in found.items()},
                           "numbers": {"stack": 2, "speed_in": 300.}})
    panel.refresh()
    check("an older cell has its steps", [s["kind"] for s in cell.steps(owner)] == [
        "belt", "repeat", "belt", "photo", "pick", "photo", "place", "end"] and cellplan.belt_data(
            owner, found["belt_in"])["speed"] == 300. and not steps.bad, steps.bad)
    yield from _run_cell(panel, 1)
    _check_run(panel, "older cell")
    panel._leave_run()
    App.closeDocument(doc.Name)
    yield 300

    # Closing a document right after the robot is made.
    for _i in range(3):
        doc = App.newDocument("Short")
        robot.create("scara")
        yield 30
        App.closeDocument(doc.Name)
        yield 300
    check("a document can be closed right away", True)


def names_steps():
    """A corner fillet outlives another length of the plate."""
    from freecad.FeatureFlow import workflow

    def plate(name):
        doc = App.newDocument(name)
        body = doc.addObject("PartDesign::Body", "Body")
        sketch = body.newObject("Sketcher::SketchObject", "Sketch")
        rectangle(sketch, 0, 0, 80, 50)
        for i in range(4):
            sketch.addConstraint(Sketcher.Constraint("Vertical" if i % 2 else "Horizontal", i))
        sketch.addConstraint(Sketcher.Constraint("DistanceX", 0, 1, 0, 2, 80))
        pad = body.newObject("PartDesign::Pad", "Pad")
        pad.Profile, pad.Length = sketch, 10
        doc.recompute()
        fillet = body.newObject("PartDesign::Fillet", "Fillet")
        fillet.Base = (pad, [f"Edge{i}" for i, e in enumerate(pad.Shape.Edges, 1)
                             if e.BoundBox.ZLength > 1])
        fillet.Radius = 5
        doc.recompute()
        return doc

    def longer(doc, length):
        doc.Sketch.setDatum(doc.Sketch.ConstraintCount - 1, length)
        doc.recompute()
        return doc.Fillet.isValid() and abs(doc.Body.Shape.BoundBox.XLength - length) < 1e-6

    old = plate("Old")
    check("files from elsewhere stay as they are", old.UseHasher)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    new = plate("New")
    check("new files keep their references", not new.UseHasher)
    check("fillet outlives other lengths", longer(new, 90.) and longer(new, 60.))
    check("nothing to do there", not workflow.can_keep_references())
    App.setActiveDocument("Old")
    yield 200
    check("can be had for older files", workflow.can_keep_references())
    Gui.runCommand("FeatureFlow_KeepReferences")
    yield 200
    check("fillet of an older file outlives other lengths", not old.UseHasher
          and longer(old, 90.) and longer(old, 60.), old.Fillet.getStatusString())


def _table_begin(name):
    from freecad.FeatureFlow import controller

    Gui.getMainWindow().resize(1600, 1000)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    c.ribbon.show_tab("robot")
    yield 200
    App.newDocument(name)
    c.robots().refresh()
    yield 200
    return c.robots()


def _plan_table(panel, places=1, clockwise=False):
    """The window for a table as it opens, then the table made from it."""
    from freecad.FeatureFlow import tableplan

    window = tableplan.Window(Gui.getMainWindow(), App.ActiveDocument, None)
    window.show()
    if places > 1:
        window.feed.setCurrentIndex(places - 1)
        window.feed.activated.emit(places - 1)
        window.diameter.setValue(900)
    if clockwise:
        window.back.click()
    window.grab().save(os.path.join(OUT, f"plan_{places}.png"))
    table = tableplan.realize(App.ActiveDocument, window.plan, window.placement())
    window.close()
    panel.refresh()
    return table, window.plan


def _check_table(panel, rounds):
    run = panel.cell.run
    good = run is not None and run.record is not None
    check("table: run without a fault", good, (panel.cell._told, run and run.error))
    if good:
        check("table: nothing hits anything", run.hits == [], [h[:3] for h in run.hits or ()])
        check("table: all parts are taken off", len(run.line.members[-1].rows) == rounds
              and not any(any(t.nests) for t in run.line.tables.values()))
        off = max(math.hypot(*r["off"][:2]) for m in run.line.members for r in m.rows)
        check("table: parts lie where they should", off < .2, off)
    return good


def table_steps():
    """An indexing table with a robot that loads and one that unloads, one step at a time."""
    import numpy as np

    from freecad.FeatureFlow import cell, cellparts, cellplan, celltable, library, robot, tableplan
    from freecad.FeatureFlow.solver.line import Table, passes, stop_of

    t = Table({"frame": np.eye(4), "many": 8, "ring": 100., "steps": 2, "time": .5})
    t.turns = [1., 3.]
    check("a table turns by its feed", abs(t.angle(2) - math.pi / 2) < 1e-9 and abs(
        t.angle(9) - math.pi) < 1e-9 and t.angle(1) == 0)
    check("what was at stop 1 is at stop 5 now", t.nest(5) == 0)
    check("with 90 degrees, odd stops only meet odd ones", passes(t.found, 1, {2, 8}) == (
        None, [3, 5, 7, 1, 3, 5, 7, 1]) and passes(t.found, 2, {8}) == (8, [4, 6]))
    check("stops have names", stop_of("Table#3") == ("Table", 3) and stop_of("Camera") is None)
    for stops, feed, places in ((8, 90, 2), (8, 45, 1), (8, -90, -2), (7, 51.43, 1), (8, 50, None),
                                (8, 360, None), (12, 90, 3)):
        check(f"{feed} degrees with {stops} stops", celltable.pitches(
            {"stops": stops, "feed": feed}) == places)

    panel = yield from _table_begin("Table")
    window = library.open_()
    check("the library has all", set(window.tiles) == set(cellparts.KINDS))
    window.search.setText(window.tiles["table"].text().split()[0])
    check("the library finds", not window.tiles["table"].isHidden()
          and window.tiles["light"].isHidden())
    window.search.clear()
    window.grab().save(os.path.join(OUT, "library.png"))
    window.close()
    table, plan = _plan_table(panel)
    doc = table.Document
    yield 200
    loader, unloader = robot.robots()
    check("proposal", {k: r[0] for k, r in plan.roles.items()} == {1: "load", 7: "unload"}
          and not plan.troubles(), plan.roles)
    for one in (loader, unloader):
        s, wrong = cellplan.measure(one)
        bad = cell.faults(one, cell.steps(one), wrong, s)
        check(f"{one.Label}: nothing wrong", not wrong and not bad, (wrong, bad))
    check("one robot is no part of the other", not [o.Label for o in cellplan.things(loader)
                                                    if o.Name in cellplan.links_of(doc)])
    doc.saveAs(os.path.join(OUT, "table.FCStd"))
    count, before = len(doc.Objects), robot.joints(unloader)
    cell.view_all()
    yield from _run_cell(panel, 4)
    run = panel.cell.run
    if not _check_table(panel, 4):
        return
    found = run.line.tables[table.Name]
    check("nobody reaches onto a turning table", not any(
        a < t0 + found.found["time"] and b > t0 for t0 in found.turns for a, b, *_r in run.line.visits))
    panel.cell._clock.stop()
    panel.cell.show_moment(int(run.record["times"].searchsorted(
        run.line.members[1].rows[0]["begin"] + 1)))
    panel.refresh()
    yield 200
    shot("table")
    check("the other robot moves", robot.joints(unloader) != before)
    check("the card tells the pace", panel.cell.tables.card.isVisible()
          and table.Label in panel.cell.tables.sum.text(), panel.cell.tables.sum.text())
    logs = [n for _p, _d, names in os.walk(cell.log_folder(loader)) for n in names]
    check("each robot has its log", len(logs) == 6, logs)
    panel._leave_run()
    check("a run leaves nothing behind", len(doc.Objects) == count and robot.joints(
        unloader) == before and table.ViewObject.Visibility)

    # Another plan for the same table.
    plan = tableplan.Plan(cellparts.sizes(table), tableplan.roles_of(table))
    check("the plan is read back", {k: r[0] for k, r in plan.roles.items()} == {
        1: "load", 7: "unload"}, plan.roles)
    plan.sizes["diameter"] = 640.
    plan.put(7, None)
    plan.put(6, "unload", unloader.Name)
    tableplan.realize(doc, plan, table.Placement, table)
    check("steps follow the plan", cell.steps(unloader)[0]["at"] == f"{table.Name}#6"
          and len(cell.steps(unloader)) == 2 and cellparts.sizes(table)["diameter"] == 640)
    plan.sizes["feed"] = 90.
    check("a plan that cannot work is told", plan.troubles())
    tableplan.realize(doc, plan, table.Placement, table)
    cell.set_steps(unloader, [dict(st, span=1) for st in cell.steps(unloader)])
    s, wrong = cellplan.measure(unloader)
    check("so are steps that cannot", 0 in cell.faults(unloader, cell.steps(unloader), wrong, s))


def table2_steps():
    """Two places further with each step, clockwise, from a file; then a table that nobody empties."""
    from freecad.FeatureFlow import cell, robot, tableplan

    panel = yield from _table_begin("Table2")
    table, plan = _plan_table(panel, 2, True)
    doc = table.Document
    check("each robot works at two stops", {k: r[0] for k, r in plan.roles.items()} == {
        1: "load", 2: "load", 3: "unload", 4: "unload"}, plan.roles)
    path = os.path.join(OUT, "table2.FCStd")
    doc.saveAs(path)
    App.closeDocument(doc.Name)
    yield 200
    App.openDocument(path)
    yield 400
    panel.refresh()
    cell.view_all()
    yield from _run_cell(panel, 4)
    if _check_table(panel, 4):
        line = panel.cell.run.line
        puts = [v[3] for v in line.visits if v[3] in (1, 2)]
        check("loads its two stops in turn", sorted(puts) == [1, 1, 2, 2] and puts[0] != puts[1], puts)
        turns = line.tables["Table"].turns
        check("two parts with each step", len([v for v in line.visits if v[3] in (
            1, 2) and turns[0] < v[0] < turns[1]]) == 2)
    shot("table2")
    panel._leave_run()
    App.closeDocument(App.ActiveDocument.Name)
    yield 200
    doc = App.newDocument("One")
    plan = tableplan.Plan(tableplan.cellparts.usual("table"))
    plan.put(1, "load", tableplan.NEW)
    table = tableplan.realize(doc, plan, App.Placement())
    panel.refresh()
    yield 200
    yield from _run_cell(panel, 12)
    run = panel.cell.run
    check("a full table is told", run is not None and run.error and "Step 4" in run.error,
          run and run.error)
    panel._leave_run()
    owner = robot.robots()[0]
    place = owner.getGlobalPlacement().multVec(App.Vector(150, 330, 0))
    cell.set_steps(owner, cell.steps(owner) + [
        dict(cell.STEPS["pick"][2], kind="pick", at=f"{table.Name}#8"),
        dict(cell.STEPS["place"][2], kind="place", point=[place.x, place.y, 150., 0.], nx=3, dx=50.)])
    panel.refresh()
    yield from _run_cell(panel, 10)
    run = panel.cell.run
    check("one robot loads and unloads", run is not None and run.record is not None and sum(
        r["on"] is None for r in run.cell.rows) >= 2, run and run.error)


def onrobot_steps():
    """The camera on a robot that has belts around it takes the photos of its sequence."""
    from freecad.FeatureFlow import catalog, cell, cellparts, cellplan, cellvision, robot, robotcamera
    from freecad.FeatureFlow.solver.line import HAND

    panel = yield from _table_begin("OnRobot")
    panel.create("scara")
    yield 200
    owner, doc = panel.owner(), App.ActiveDocument
    for kind in ("belt", "bush", "light", "camera"):
        sizes, place = cellplan.fitting(owner, kind, doc)
        cellparts.add(doc, kind, sizes).Placement = place
        doc.recompute()
    panel.refresh()
    yield 200
    check("the button is there with belts, too", catalog.active("FeatureFlow_Robot_camera")
          and panel.camera_card.isVisible() and panel.camera_add.isVisible())
    panel.camera_add.click()
    yield 200
    check("its picture is seen", robotcamera.data(owner) and panel.picture.isVisible())
    steps = panel.cell.steps
    for kind in ("belt", "photo", "pick", "place"):
        steps.add(kind)
    steps.row = 1
    steps.refresh(owner, *cellplan.measure(owner))
    steps.set("camera", HAND)
    steps.row = 2
    steps.set("at", HAND)
    tip = robot.tip(owner).Base
    steps.row = 3
    steps.set("at", "")
    steps.set("point", [round(tip.x * .5, 1), -250., 0., 0.])
    yield 100
    check("all steps fit", not steps.bad, steps.bad)
    cellplan.set_belt(owner, cellplan.standard(doc, "belt")[0], scatter=10.)
    steps.row = 1
    steps.refresh(owner, *cellplan.measure(owner))
    before = robot.joints(owner)
    steps._go_there()
    yield 100
    check("goes to where it takes the photo", robot.joints(owner) != before)
    yield from _run_cell(panel, 3)
    run = panel.cell.run
    check("on the robot: run without a fault", run is not None and run.record is not None,
          (panel.cell._told, run and run.error))
    if run is None or run.record is None:
        return
    off = [math.hypot(*(r["seen"][:2] - run.cell.pose(r["item"], r["photo"])[:2, 3]))
           for r in run.cell.rows]
    check("it sees where the part lies", len(off) == 3 and max(off) < .3, off)
    panel.cell._clock.stop()
    panel.cell.show_moment(int(run.record["times"].searchsorted(run.photos[1]["time"])))
    yield 200
    shot("onrobot")
    for moment in (run.photos[1]["moment"], None):
        window = cellvision.open_window(panel, HAND, moment)
        yield 100
        check("image processing shows its picture", window._start is not None and not window._told,
              window._told)
        window.close()
    panel._leave_run()
    steps.row = 1
    steps._take_over()
    check("a place of one's own is kept", cell.steps(owner)[1]["joints"] == robot.joints(owner))


def closing_steps():
    """A document is closed while the pointer is over its robot: FreeCAD crashed now and then."""
    from freecad.FeatureFlow import controller

    Gui.activateWorkbench("FeatureFlowWorkbench")
    yield 800
    c = controller.instance()
    c.ribbon.show_tab("robot")
    App.newDocument("Start")
    panel = c.robots()
    for k in range(25):
        doc = App.newDocument(f"Closing{k}")
        panel.refresh()
        panel.create("scara")
        yield 120
        drag = panel.drag
        drag._hover = 0
        drag._cursor(QtCore.Qt.OpenHandCursor)
        QtCore.QCoreApplication.sendEvent(drag._area.viewport(), QtCore.QEvent(QtCore.QEvent.Leave))
        App.closeDocument(doc.Name)
        yield 100
    check("a robot under the pointer can be closed", panel.drag._owner is None)


class NoPaint(QtCore.QObject):
    """Without a window there is no OpenGL, and the 3D view crashes when it paints."""

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Paint and obj.isWidgetType():
            parent = obj.parentWidget()
            return parent is not None and "View3DInventor" in parent.metaObject().className()
        return False


if HIDDEN:
    no_paint = NoPaint()
    QtWidgets.QApplication.instance().installEventFilter(no_paint)


def drive(gen):
    try:
        delay = next(gen)
    except StopIteration:
        return finish()
    except Exception:
        check("no exception", False, traceback.format_exc())
        shot("exception")
        return finish()
    QtCore.QTimer.singleShot(delay, lambda: drive(gen))


def finish():
    print("FAILED %d" % len(failed) if failed else "ALL PASSED", file=LOG, flush=True)
    LOG.close()
    os._exit(1 if failed else 0)


QtCore.QTimer.singleShot(2500, lambda: drive(
    {"relations": relation_steps, "mates": mate_steps, "mates2": mate2_steps,
     "dimension": dimension_steps, "layout": layout_steps, "theme": theme_steps,
     "theme_restart": theme_restart_steps, "drawing": drawing_steps, "dims": dims_steps,
     "simulation": simulation_steps, "studies": studies_steps, "motion": motion_steps, "flow": flow_steps,
             "strength": strength_steps, "fem": fem_steps, "native": native_steps,
             "examples": example_steps,
             "sheet": sheet_steps, "robot": robot_steps, "axes": axes_steps, "cell": cell_steps, "closing": closing_steps,
             "table": table_steps, "table2": table2_steps, "onrobot": onrobot_steps, "names": names_steps,
             "owncell": owncell_steps, "form": form_steps, "vision": vision_steps,
     "print": print_steps, "corner": corner_steps, "claude": claude_steps}.get(
        os.environ.get("FEATUREFLOW_TEST"), steps)()))
