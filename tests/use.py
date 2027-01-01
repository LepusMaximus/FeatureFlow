# SPDX-License-Identifier: LGPL-2.1-or-later
"""Uses the example files the way they are meant, and looks at the results.

AUDIT_EXAMPLES=<folder> SCRIPT=use.py LIMIT=900 VISIBLE=1 tests/run.sh <output>
USE_ONLY=<numbers, such as 1,5,10> takes only some of them.
"""
import os
import sys
import time
import traceback

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtWidgets

sys.path.insert(0, os.path.dirname(os.path.abspath(
    os.path.join(os.environ.get("TESTS", ""), "audit.py"))))
os.environ["SCRIPT"] = "use.py"
import audit
from audit import OUT, controller, dialogs, errors, log, report_text, spin, trouble

EX = os.environ["AUDIT_EXAMPLES"]
failed = []
mark = [0]


def check(name, ok, info=""):
    log("ok  " if ok else "FAIL", name, str(info)[:600].replace("\n", " ⏎ "))
    if not ok:
        failed.append(name)


def quiet(name):
    """No error since the last time, neither printed nor shown."""
    spin(450)
    controller()._tick()
    spin(60)
    bad = trouble(mark[0])
    check("no errors: " + name, not bad and not dialogs, "; ".join(dialogs) + " " + bad)
    del errors[:], dialogs[:]
    mark[0] = len(report_text())


def shot(name):
    Gui.SendMsgToActiveView("ViewFit")
    spin(200)
    Gui.getMainWindow().grab().save(os.path.join(OUT, name + ".png"))
    try:
        Gui.ActiveDocument.ActiveView.saveImage(os.path.join(OUT, name + "_view.png"), 900, 600,
                                                "Current")
    except Exception:
        pass


def wait(running, seconds=200):
    until = time.time() + seconds
    while running() and time.time() < until:
        spin(100)
    return not running()


def calculate(panel, name, action=None):
    (action or panel.calculate)()
    done = wait(panel.runner.running)
    check(name + " ends", done)
    if not done:
        panel.runner.cancel() if hasattr(panel.runner, "cancel") else None
    from freecad.FeatureFlow import simulation
    target = panel.target()
    found = simulation.result(target, simulation.result_kind(target))
    check(name + " has a result", found is not None and not panel._message, panel._message)
    texts = [w.text() for w in panel.result_card.findChildren(QtWidgets.QLabel) if w.isVisible()]
    log("     ", name, " / ".join(t.replace("\n", " ") for t in texts if t)[:700])
    quiet(name)
    return found


def face(obj, test):
    for i, f in enumerate(obj.Shape.Faces, 1):
        if test(f):
            return f"Face{i}"
    raise LookupError("no such face")


def select(obj, *subs):
    Gui.Selection.clearSelection()
    for sub in subs or ("",):
        Gui.Selection.addSelection(obj.Document.Name, obj.Name, sub)
    spin(50)


def run(command):
    Gui.runCommand(command)
    spin(300)


def invalid(doc):
    return [o.Label for o in doc.Objects if not o.isValid() or "Invalid" in o.State]


def drawing(doc, name, parts=False):
    Gui.Selection.clearSelection()
    run("FeatureFlow_Drawing")
    page = next((o for o in doc.Objects if o.TypeId == "TechDraw::DrawPage"), None)
    check(name + ": sheet", page is not None and len(page.Views) >= 1)
    spin(1500)
    for command in ("FeatureFlow_ModelItems", "FeatureFlow_CenterLines",
                    "FeatureFlow_ArrangeDimensions", "FeatureFlow_InterruptLines"):
        on = Gui.Command.get(command).isActive()
        check(f"{name}: {command} can be used", on)
        if on:
            run(command)
            quiet(f"{name}: {command}")
    if parts:
        run("FeatureFlow_PartsList")
        quiet(name + ": parts list")
        check(name + ": balloons", any(o.TypeId == "TechDraw::DrawViewBalloon"
                                       for o in doc.Objects))
    dims = [o for o in doc.Objects if o.TypeId == "TechDraw::DrawViewDimension"]
    log("     ", name, f"{len(dims)} dimensions, {len(page.Views)} views")
    from freecad.FeatureFlow import drawdxf
    path = os.path.join(OUT, name + ".dxf")
    try:
        writer = getattr(drawdxf, "write", None)
        if writer:
            writer(page, path)
            check(name + ": DXF", os.path.getsize(path) > 2000)
    except Exception:
        check(name + ": DXF", False, traceback.format_exc())
    shot(name + "_sheet")
    quiet(name + ": sheet")


def check_print(name):
    controller().ribbon.show_tab("print")
    spin(300)
    panel = controller().printing()
    run("FeatureFlow_Print_check")
    wait(lambda: panel.report is None and not panel._message, 60)
    spin(500)
    report = panel.report
    check(name + ": print check", report is not None, panel._message)
    if report is None:
        return
    count = len(report.open())
    log("     ", name, f"{count} spots:", "; ".join(
        w.text().replace("\n", " ") for w in panel.findChildren(QtWidgets.QLabel)
        if w.isVisible() and w.text())[:900])
    shot(name + "_print")
    quiet(name + ": print check")
    for _turn in range(min(count + 2, 12)):
        if not Gui.Command.get("FeatureFlow_Print_next").isActive():
            break
        run("FeatureFlow_Print_next")
        quiet(f"{name}: next spot")
        if Gui.Command.get("FeatureFlow_Print_fix").isActive():
            run("FeatureFlow_Print_fix")
            spin(1500)
            check(name + ": model is sound after the repair", not invalid(App.ActiveDocument),
                  invalid(App.ActiveDocument))
            quiet(f"{name}: repair")
    left = len(panel.report.open()) if panel.report else -1
    check(name + ": fewer spots than before", 0 <= left <= count, f"{count} -> {left}")
    if Gui.Command.get("FeatureFlow_Print_better").isActive():
        run("FeatureFlow_Print_better")
        quiet(name + ": best position")
    shot(name + "_print_after")


def studies(name, kinds):
    controller().ribbon.show_tab("simulation")
    spin(300)
    panel = controller().simulation()
    for kind in kinds:
        panel.choose_study(kind)
        quiet(f"{name}: {kind} chosen")
        from freecad.FeatureFlow import simulation
        lacking = simulation.missing(panel.target())
        if lacking:
            log("     ", name, kind, "needs", " ".join(lacking))
            continue
        calculate(panel, f"{name}: {kind}")
        shot(f"{name}_{kind}")
        for field in ("stress", "move", "safety"):
            if kind in ("static", "heat", "dynamic"):
                panel.show_field(field)
        quiet(f"{name}: {kind} fields")
    return panel


def plate(doc):
    sketch = doc.Sketch
    named = [i for i, c in enumerate(sketch.Constraints) if c.Type in ("DistanceX", "DistanceY",
                                                                       "Distance")]
    before = doc.Body.Shape.Volume
    sketch.setDatum(named[0], sketch.Constraints[named[0]].Value * 1.1)
    doc.recompute()
    check("plate: another size", not invalid(doc) and abs(doc.Body.Shape.Volume - before) > 1,
          invalid(doc))
    doc.Body.ViewObject.show()
    top = face(doc.Body, lambda f: f.normalAt(0, 0).z > .99 and f.Area > 500)
    select(doc.Body, doc.Body.Tip.Name + "." + top)
    run("FeatureFlow_Sketch")
    import Part
    sketch = controller() and __import__("freecad.FeatureFlow.workflow", fromlist=["x"]
                                         ).edited_sketch()
    check("plate: a sketch on a face", sketch is not None)
    quiet("plate: sketch")
    if sketch is not None:
        sketch.addGeometry(Part.Circle(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 6))
        before = doc.Body.Shape.Volume
        run("FeatureFlow_ExtrudeBoss")
        spin(500)
        check("plate: the boss asks for its length", bool(Gui.Control.activeDialog()))
        for box in Gui.getMainWindow().findChildren(QtWidgets.QDialogButtonBox):
            ok = box.button(QtWidgets.QDialogButtonBox.Ok)
            if ok and ok.isVisible():
                ok.click()
        spin(400)
        check("plate: the boss adds material", doc.Body.Shape.Volume > before + 1 and not invalid(doc))
    shot("plate")
    quiet("plate: boss")
    controller().ribbon.show_tab("simulation")  # a study must not hide the part from the drawing
    controller().simulation().new_study()
    quiet("plate: study")
    drawing(doc, "plate")


def holder(doc):
    check_print("holder")


def shaft(doc):
    check_print("shaft")


def crank(doc):
    controller().ribbon.show_tab("simulation")
    spin(300)
    panel = controller().simulation()
    studies("crank", ["motion"])
    shot("crank")
    panel._play()
    spin(800)
    panel._play()
    quiet("crank: played")
    studies("crank", ["static", "frequency", "flow"])
    controller().ribbon.show_tab("assembly")
    quiet("crank: assembly tab")
    drawing(doc, "crank", True)


def beam(doc):
    from freecad.FeatureFlow import simulation
    panel = studies("beam", ["static", "frequency", "buckling", "dynamic", "flow"])
    panel.choose_study("static")
    calculate(panel, "beam: optimized", panel.optimize)
    shot("beam_optimized")
    check("beam: there is a lighter shape", simulation.shape_mesh(panel.target()) is not None)
    if simulation.shape_mesh(panel.target()) is not None:
        panel.make_solid()
        quiet("beam: solid of it")
    panel.choose_study("heat")
    ends = [face(doc.Body, lambda f, s=s: abs(f.normalAt(0, 0).x - s) < 1e-3) for s in (1, -1)]
    for name, number in zip(ends, (100, 20)):
        simulation.add(panel.target(), "temperature", [name], number)
    calculate(panel, "beam: heat")
    shot("beam_heat")
    panel.choose_study("static")
    run("FeatureFlow_Sim_fem")
    wait(panel.runner.running)
    quiet("beam: in FEM")
    log("     ", "objects", ", ".join(o.Name for o in doc.Objects))
    for tab in ("simulation", "fem", "robot", "print", "assembly", "simulation"):
        controller().ribbon.show_tab(tab)
        quiet("beam with FEM data: tab " + tab)
    panel.wind_tunnel()
    quiet("beam with FEM data: wind tunnel")
    calculate(panel, "beam with FEM data: flow")
    shot("beam_flow_fem")
    check_print("beam")


def elbow(doc):
    panel = studies("elbow", ["flow"])
    panel._play()
    spin(700)
    quiet("elbow: played")
    shot("elbow")


def robot_run(name, seconds):
    controller().ribbon.show_tab("robot")
    spin(800)
    quiet(name + ": tab")
    panel = controller().robots()
    from freecad.FeatureFlow import cell
    own = cell.data(panel.owner()) is not None
    run("FeatureFlow_Robot_run")
    start = time.time()
    went = False
    playing = panel.cell.playing if own and hasattr(panel, "cell") else panel.playing
    while time.time() - start < seconds:
        spin(200)
        now = playing()
        went = went or now
        if went and not now:
            break
    check(name + ": runs", went, panel._message)
    shot(name)
    if playing():
        run("FeatureFlow_Robot_run")
    log("     ", name, " / ".join(
        w.text().replace("\n", " ") for w in panel.findChildren(QtWidgets.QLabel)
        if w.isVisible() and w.text())[:1200])
    quiet(name + ": run")
    return panel


def cube(doc):
    panel = robot_run("robot", 60)
    for action in ("toggle_clashes",):
        getattr(panel, action)()
        spin(3000)
        quiet("robot: " + action)
    robot_run("robot_clashes", 60)
    panel.drag_axes()
    quiet("robot: axes by mouse")
    panel.drag_axes()
    panel.add_camera() if Gui.Command.get("FeatureFlow_Robot_camera").isActive() else None
    spin(1000)
    shot("robot_camera")
    quiet("robot: camera")


def stack(doc):
    robot_run("cell", 150)


def main():
    if os.environ.get("AUDIT_LANGUAGE"):
        Gui.setLocale(os.environ["AUDIT_LANGUAGE"])
    Gui.getMainWindow().resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    spin(600)
    controller().window.isActiveWindow = lambda: True
    todo = dict(enumerate((
        plate, holder, shaft, crank, beam, elbow, cube, stack, stack, stack, stack, stack), 1))
    only = os.environ.get("USE_ONLY")
    only = [int(n) for n in only.split(",")] if only else list(todo)
    for path in sorted(os.listdir(EX)):
        number = int("0" + path.split(" ")[0]) if path.split(" ")[0].isdigit() else 0
        if number not in only or not path.endswith(".FCStd"):
            continue
        audit.DOC = os.path.join(EX, path)
        log("=====", path)
        try:
            doc = audit.open_doc()
            spin(500)
            Gui.SendMsgToActiveView("ViewFit")
            quiet("opened")
            check("sound after opening", not invalid(doc), invalid(doc))
            for o in doc.Objects:
                o.touch()
            doc.recompute()
            check("sound after a rebuild", not invalid(doc), invalid(doc))
            quiet("rebuilt")
            todo[number](doc)
        except Exception:
            check("no exception", False, traceback.format_exc())
        audit.close()
        quiet("closed")
    log(f"FAILED {len(failed)}" if failed else "ALL PASSED")
    audit.LOG.close()
    os._exit(1 if failed else 0)


audit.QtCore.QTimer.singleShot(2500, main)
