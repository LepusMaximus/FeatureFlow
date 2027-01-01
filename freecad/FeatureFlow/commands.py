# SPDX-License-Identifier: LGPL-2.1-or-later
import os

import FreeCAD as App
import FreeCADGui as Gui

from . import catalog, cell, cellpanel, cellparts, cellplan, centers, drawdims, drawdxf, drawing, drawlayout, library, mates, relations, robot, robotcamera, sheet, simulation, workflow
from .catalog import N, tr


class _Command:
    def __init__(self, text, tip, icon, run, active=None):
        self.text, self.tip, self.icon = text, tip, icon
        self.run, self.active = run, active

    def GetResources(self):
        return {"MenuText": tr(self.text), "ToolTip": tr(self.tip), "Pixmap": self.icon}

    def IsActive(self):
        return self.active() if self.active else True

    def Activated(self, _index=0):
        self.run()


def _own(name):
    """An icon that FreeCAD does not have."""
    return os.path.join(os.path.dirname(__file__), "resources", "modern", "Light",
                        f"FeatureFlow_{name}.svg")


def _feature(name):
    return lambda: workflow.sketch_feature(name)


def _has_view():
    return Gui.ActiveDocument is not None


def _on_page():
    return drawing.active_page() is not None


def _show_options():
    from . import controller

    controller.instance().show_options()


def _draw_tool(kind):
    def run():
        from . import controller

        controller.instance().tool.start(kind)

    return run


def _panel(action, *args):
    def run():
        from . import controller

        getattr(controller.instance().simulation(), action)(*args)

    return run


def _tab(key):
    def run():
        from . import controller

        controller.instance().ribbon.show_tab(key)

    return run


def _simulation(key):
    """Whether the study has what the command needs."""
    def active():
        from . import controller

        if App.ActiveDocument is None:
            return False
        if key == "guide":
            return True
        target = simulation.study()
        if key == "study":
            return target is None
        if key == "flow":
            return target is None or not controller.instance().simulation().runner.running()
        if target is None or controller.instance().simulation().runner.running():
            return False
        if key in ("keep", "optimize") and (
                simulation.study_kind(target) != "static"
                or simulation.is_assembly(simulation.part(target))):
            return False
        if key == "fem":
            return simulation.study_kind(target) in ("static", "frequency", "buckling", "heat")
        if key in ("run", "optimize"):
            return not simulation.missing(target)
        if key in ("solid", "stl"):
            return simulation.shape_mesh(target) is not None
        found = simulation.result(target, simulation.result_kind(target))
        return key not in ("stress", "move", "safety") or bool(found and found.MaxStress)

    return active


def _robot(action, *args):
    def run():
        from . import controller

        getattr(controller.instance().robots(), action)(*args)

    return run


def _has_robot():
    return bool(robot.robots())


def _can_teach():
    """With belts and fixed cameras the steps of a sequence take the place of some of these."""
    return any(not cellpanel.has(o) for o in robot.robots())


def _has_vision():
    return any(cellpanel.has(o) and (cellplan.standard(o.Document, "camera") or robotcamera.data(o))
               for o in robot.robots())


def _has_program():
    return any(robot.steps(o) or cell.steps(o) for o in robot.robots())


def _printing(action, *args):
    def run():
        from . import controller

        getattr(controller.instance().printing(), action)(*args)

    return run


def _print_state(key):
    def active():
        from . import controller

        if App.ActiveDocument is None:
            return False
        if key in ("check", "save"):
            return True
        panel = controller.instance()
        if not panel.preparing():
            return False
        panel = panel.printing()
        if key == "face":
            return Gui.Selection.hasSelection()
        if panel.report is None:
            return False
        return {"next": bool(panel.report.open()), "back": bool(panel.report.open()),
                "fix": panel.offer is not None, "better": panel.report.better is not None}[key]

    return active


def _show_relations():
    from . import controller

    controller.instance().relation_bar.update_now(True)


def _entities():
    sketch = workflow.edited_sketch()
    return sketch, (relations.selected(sketch) or []) if sketch else []


def _apply_relation(key):
    def run():
        sketch, entities = _entities()
        error = relations.apply(sketch, key, entities)
        if error:
            App.Console.PrintWarning(error + "\n")
            Gui.getMainWindow().statusBar().showMessage(error, 6000)

    return run


def _mate():
    from . import controller

    if mates.active_assembly() is None:
        found = [o for o in App.ActiveDocument.Objects
                 if o.isDerivedFrom("Assembly::AssemblyObject")]
        if len(found) != 1:
            Gui.getMainWindow().statusBar().showMessage(
                tr("Double-click the assembly to work on first."), 6000)
            return
        Gui.ActiveDocument.setEdit(found[0])
    if not controller.instance().relation_bar.ask():
        Gui.getMainWindow().statusBar().showMessage(
            tr("Select faces, edges or points of two parts (hold Ctrl or Cmd)."), 8000)


def _mate_entities():
    assembly = mates.active_assembly()
    if assembly is None or Gui.Control.activeDialog():
        return assembly, []
    return assembly, mates.selected(assembly) or []


def _apply_mate(key):
    def run():
        assembly, entities = _mate_entities()
        message = mates.apply(assembly, key, entities)
        if message:
            Gui.getMainWindow().statusBar().showMessage(message, 6000)

    return run


def _mate_fits(key):
    def active():
        assembly, entities = _mate_entities()
        return bool(entities) and key in mates.applicable(assembly, entities)

    return active


def _fits(key):
    def active():
        sketch, entities = _entities()
        return bool(entities) and key in relations.applicable(sketch, entities)

    return active


COMMANDS = {
    "FeatureFlow_Sketch": _Command(
        N("Sketch"),
        N("Start a sketch on the selected plane or face, edit the selected sketch, "
          "or leave the open sketch"),
        "Sketcher_NewSketch", workflow.toggle_sketch),
    "FeatureFlow_ExtrudeBoss": _Command(
        N("Extruded Boss"),
        N("Add material by extruding a sketch. Starts a sketch if there is none"),
        "PartDesign_Pad", _feature("PartDesign_Pad")),
    "FeatureFlow_RevolveBoss": _Command(
        N("Revolved Boss"),
        N("Add material by revolving a sketch. Starts a sketch if there is none"),
        "PartDesign_Revolution", _feature("PartDesign_Revolution")),
    "FeatureFlow_ExtrudeCut": _Command(
        N("Extruded Cut"),
        N("Remove material by extruding a sketch. Starts a sketch if there is none"),
        "PartDesign_Pocket", _feature("PartDesign_Pocket"), _has_view),
    "FeatureFlow_RevolveCut": _Command(
        N("Revolved Cut"),
        N("Remove material by revolving a sketch. Starts a sketch if there is none"),
        "PartDesign_Groove", _feature("PartDesign_Groove"), _has_view),
    "FeatureFlow_NormalTo": _Command(
        N("Normal To"), N("Look straight at the open sketch or the selected face"),
        "Sketcher_ViewSketch", workflow.normal_to, _has_view),
    "FeatureFlow_KeepReferences": _Command(
        N("Keep References"),
        N("For files made before: fillets and other features keep their edges and faces when a "
          "dimension changes. New files have this from the start"),
        "PartDesign_Fillet", workflow.keep_references, workflow.can_keep_references),
    "FeatureFlow_Options": _Command(
        N("FeatureFlow Options"), N("Mouse, keys and command bar settings"),
        "preferences-system", _show_options),
    "FeatureFlow_Relations": _Command(
        N("Add Relation"),
        N("Show the relations that fit the selected sketch entities, and the existing ones"),
        "Constraint_PointOnPoint", _show_relations, lambda: bool(_entities()[1])),
    "FeatureFlow_Drawing": _Command(
        N("Drawing from Model"),
        N("Sheet with front, top, side and isometric view of the selected part or assembly"),
        "TechDraw_TreePage", drawing.create, lambda: App.ActiveDocument is not None),
    "FeatureFlow_ModelItems": _Command(
        N("Model Dimensions"),
        N("Bring the dimensions of the model's sketches and features onto the sheet"),
        "TechDraw_LandmarkDimension", drawdims.model_items, _on_page),
    "FeatureFlow_Ordinate": _Command(
        N("Ordinate Dimensions"),
        N("Click an edge or a zero point, then everything to measure from there. Each number "
          "stands at its own line; drag it aside to bend the line"),
        "TechDraw_ExtensionCreateHorizCoordDimension", _draw_tool("ordinate"), _on_page),
    "FeatureFlow_Baseline": _Command(
        N("Dimensions from an Edge"),
        N("Click an edge or a zero point, then everything to measure from there with "
          "parallel dimensions"),
        "TechDraw_ExtensionCreateVertCoordDimension", _draw_tool("baseline"), _on_page),
    "FeatureFlow_ArrangeDimensions": _Command(
        N("Arrange Dimensions"),
        N("Even spacing: the first dimension 10 mm from the outline, each further one 7 mm. "
          "For the selected views or dimensions, or for the whole sheet"),
        "TechDraw_ExtensionPosHorizChainDimension", drawlayout.arrange_all, _on_page),
    "FeatureFlow_InterruptLines": _Command(
        N("Interrupt Lines"),
        N("Interrupt extension and dimension lines where they cross other dimensions. For the "
          "selected dimensions or for all. Click again to close the lines"),
        "TechDraw_ExtensionShortenLine", drawlayout.toggle_interrupt, _on_page),
    "FeatureFlow_ExportDXF": _Command(
        N("Export DXF"),
        N("Save the sheet as DXF, with ordinates and interrupted lines as they are shown"),
        _own("ExportDXF"), drawdxf.export, _on_page),
    "FeatureFlow_CenterLines": _Command(
        N("Center Lines"),
        N("Center marks and center lines for all holes and round parts, in the selected "
          "views or in all. Click again to remove them"),
        "TechDraw_ExtensionCircleCenterLines", centers.toggle, _on_page),
    "FeatureFlow_DrawingStandard": _Command(
        N("Apply DIN EN ISO"),
        N("Line widths, line types, arrows and lettering of this drawing after DIN EN ISO. "
          "New drawings have them from the start"),
        "TechDraw_TreePage", centers.apply_standard, _on_page),
    "FeatureFlow_PartsList": _Command(
        N("Parts List"),
        N("Parts list with a numbered balloon for each part of the assembly. "
          "Click again after a change to add new parts"),
        "Assembly_BillOfMaterials", drawing.parts_list, _on_page),
    "FeatureFlow_Mate": _Command(
        N("Mate"),
        N("Show the mates that fit the two selected parts, and the existing ones"),
        "Assembly_CreateJointFixed", _mate, lambda: App.ActiveDocument is not None),
}
for _key, _label, _tip, _pixmap, _run in (
    ("study", N("New Study"), N("Calculate how strong a part is, step by step"),
     _own("Sim_study"), _panel("new_study")),
    ("fixed", N("Fix"), N("The selected faces cannot move"), _own("Sim_fixed"),
     _panel("add", "fixed")),
    ("force", N("Force"), N("A force on the selected faces, spread evenly"),
     _own("Sim_force"), _panel("add", "force")),
    ("pressure", N("Pressure"), N("A pressure on the selected faces"),
     _own("Sim_pressure"), _panel("add", "pressure")),
    ("temperature", N("Temperature"), N("The selected faces have this temperature"),
     _own("Sim_temperature"), _panel("add", "temperature")),
    ("heat", N("Heating Power"), N("Heat that flows into the selected faces, in watts"),
     _own("Sim_heat"), _panel("add", "heat")),
    ("convection", N("Air or Liquid"), N("The selected faces give off heat to air or a liquid"),
     _own("Sim_convection"), _panel("add", "convection")),
    ("slide", N("Sliding Support"),
     N("The selected faces can slide, but not move at right angles. Also for symmetry"),
     _own("Sim_slide"), _panel("add", "slide")),
    ("round", N("Bearing"), N("Holds a bore or a shaft outward, along or against turning"),
     _own("Sim_round"), _panel("add", "round")),
    ("elastic", N("Elastic Support"), N("The selected faces rest on something that gives way"),
     _own("Sim_elastic"), _panel("add", "elastic")),
    ("shift", N("Given Movement"), N("Moves the selected faces by a distance, or holds single "
                                     "directions"),
     _own("Sim_shift"), _panel("add", "shift")),
    ("torque", N("Torque"), N("Turns the selected faces around their axis"),
     _own("Sim_torque"), _panel("add", "torque")),
    ("bearing", N("Bearing Load"), N("A shaft or bolt that presses on one half of a bore"),
     _own("Sim_bearing"), _panel("add", "bearing")),
    ("remote", N("Remote Force"), N("A force and a moment that act away from the selected faces"),
     _own("Sim_remote"), _panel("add", "remote")),
    ("weight", N("Weight"), N("The weight of the parts, or another acceleration"),
     _own("Sim_weight"), _panel("add", "weight")),
    ("spin", N("Rotation"), N("The pull outward while everything turns around the axis of the "
                              "selected face"),
     _own("Sim_spin"), _panel("add", "spin")),
    ("radiation", N("Radiation"), N("The selected faces radiate heat"),
     _own("Sim_radiation"), _panel("add", "radiation")),
    ("source", N("Heat Source Inside"), N("Heat that arises in the whole part, in watts"),
     _own("Sim_source"), _panel("add", "source")),
    ("finer", N("Finer Mesh"), N("Smaller elements at the selected faces"),
     _own("Sim_finer"), _panel("add", "finer")),
    ("mesh", N("Check mesh"), N("Makes the mesh only and shows how good its elements are"),
     _own("Sim_mesh"), _panel("show_mesh")),
    ("fem", N("Open in FEM"),
     N("The same study in FreeCAD's own FEM workbench, with its solver and mesh"),
     _own("Sim_fem"), _panel("open_fem")),
    ("guide", N("Guided Simulation"), N("Back to the panel that leads through a study"),
     _own("Sim_guide"), _tab("simulation")),
    ("keep", N("Keep Material"), N("These faces stay when the shape is optimized"),
     "Part_Box_Parametric", _panel("add", "keep")),
    ("flow", N("Wind Tunnel"),
     N("See how air or a liquid flows around the part, or through it, in color and moving"),
     _own("Sim_flow"), _panel("wind_tunnel")),
    ("run", N("Calculate"), N("Make the mesh and calculate stress, deflection and safety"),
     _own("Sim_run"), _panel("calculate")),
    ("stress", N("Stress"), N("Show the stress in color on the part"),
     "Std_RandomColor", _panel("show_field", "stress")),
    ("move", N("Deflection"), N("Show in color how far each place moves"),
     _own("Sim_move"), _panel("show_field", "move")),
    ("safety", N("Safety Factor"), N("Show in color how much reserve each place has"),
     "Part_CheckGeometry", _panel("show_field", "safety")),
    ("optimize", N("Optimize Shape"),
     N("Take away the material that carries little. The result is checked afterwards"),
     "Part_Cut", _panel("optimize")),
    ("solid", N("Use as Body"),
     N("A solid body for further features, assemblies and drawings"),
     "Part_Shape_from_Mesh", _panel("make_solid")),
    ("stl", N("Save STL"), N("For 3D printing"), "document-save", _panel("save_stl")),
):
    COMMANDS["FeatureFlow_Sim_" + _key] = _Command(_label, _tip, _pixmap, _run, _simulation(_key))
for _key, _label, _tip, _run, _active in (
    ("new", N("New Robot"), N("A SCARA, an arm with 5 or 6 axes, or an assembly as a robot"),
     _robot("new_robot"), None),
    ("setup", N("Set Up"), N("Sizes, limits and speeds of the axes, and the tool"),
     _robot("set_up"), _has_robot),
    ("ptp", N("Point (PTP)"), N("PTP: a point that all axes reach together, on the fastest way"),
     _robot("teach", "ptp"), _has_robot),
    ("lin", N("Line (LIN)"),
     N("LIN: the tool moves on a straight line to where the robot is now"),
     _robot("teach", "lin"), _has_robot),
    ("circ", N("Arc (CIRC)"),
     N("CIRC: an arc. Click once at a place on the arc and again at its end"),
     _robot("teach", "circ"), _can_teach),
    ("camera", N("Camera"), N("Put a camera on the robot, or set it up"),
     _robot("set_up_camera"), _has_robot),
    ("photo", N("Photo"), N("The robot stops and takes a picture with its camera"),
     _robot("teach", "photo"), _has_robot),
    ("wait", N("Wait"), N("The robot waits at this point of the program"),
     _robot("teach", "wait"), _has_robot),
    ("close", N("Close Gripper"), N("The gripper takes the part at the tool and carries it"),
     _robot("teach", "close"), _can_teach),
    ("open", N("Open Gripper"), N("The gripper lets go of its part"),
     _robot("teach", "open"), _can_teach),
    ("run", N("Run Program"), N("Run the robot's program or pause it"), _robot("start"),
     _has_program),
    ("drag", N("Axes by Mouse"),
     N("Take a link of the robot in the 3D view and pull: its axis turns or slides"),
     _robot("drag_axes"), _has_robot),
    ("home", N("Home Position"), N("Back to the home position"), _robot("go_home"), _has_robot),
    ("vision", N("Image Processing"),
     N("See step by step how the cameras find the parts, and put the steps together yourself"),
     _robot("open_vision"), _has_vision),
    ("piece", N("Workpiece"), N("A flat part that the robot is to carry"),
     lambda: cellparts.insert("part"), None),
    ("belt", N("Conveyor Belt"), N("A belt in your sizes"), lambda: cellparts.insert("belt"), None),
    ("light", N("Light Barrier"), N("A sensor across a belt"), lambda: cellparts.insert("light"),
     None),
    ("stand", N("Camera on a Stand"), N("A fixed camera that looks down"),
     lambda: cellparts.insert("camera"), None),
    ("carrier", N("Carrier"), N("A plate that carries parts on a belt"),
     lambda: cellparts.insert("carrier"), None),
    ("cover", N("Cover over a Belt"), N("A tunnel over a belt"), lambda: cellparts.insert("cover"),
     None),
    ("library", N("Library"),
     N("Belts, indexing tables, light barriers, cameras and parts to put around a robot"),
     lambda: library.open_(), None),
    ("resize", N("Change Sizes"), N("New sizes for the selected standard part"),
     lambda: cellparts.resize(cellparts.chosen()), lambda: cellparts.chosen() is not None),
):
    COMMANDS["FeatureFlow_Robot_" + _key] = _Command(
        _label, _tip, _own("Robot_" + _key), _run, _active)
for _key, _label, _tip, _run in (
    ("check", N("Print Check"),
     N("Finds what a filament printer cannot make well, and leads you from spot to spot"),
     _printing("check")),
    ("back", N("Previous Spot"), N("Back to the spot before"), _printing("step", -1)),
    ("next", N("Next Spot"), N("On to the next spot that should be changed"),
     _printing("step", 1)),
    ("fix", N("Repair"), N("Changes the model at this spot, if there is a clear way"),
     _printing("repair")),
    ("better", N("Best Position"), N("Lay the part down so that it needs the fewest supports"),
     _printing("take_better")),
    ("face", N("Face on the Bed"), N("The selected flat face lies on the bed of the printer"),
     _printing("face_down")),
    ("save", N("Save for Slicer"), N("3MF or STL, the way the part lies on the bed"),
     _printing("save")),
):
    COMMANDS["FeatureFlow_Print_" + _key] = _Command(
        _label, _tip, _own("Print_" + _key), _run, _print_state(_key))
for _key, (_label, _tip, _native, _uses, _question) in sheet.TOOLS.items():
    COMMANDS["FeatureFlow_Sheet_" + _key] = _Command(
        _label, _tip, _own("Sheet_" + _key), lambda key=_key: sheet.run(key))
COMMANDS.update({
    "FeatureFlow_Sheet_install": _Command(
        N("Install SheetMetal"), N("The sheet metal tools come from the free addon SheetMetal"),
        "AddonManager", sheet.install),
    "FeatureFlow_Sheet_flat": _Command(
        N("Flat Pattern"), N("Show the part unfolded, up to date with all changes. Click again to "
                             "see it folded"),
        _own("Sheet_flat"), sheet.toggle_flat, sheet.ready),
    "FeatureFlow_Sheet_kfactor": _Command(
        N("K-Factor and Bend Lines"), N("Settings of the flat pattern: K-factor or material table, "
                                        "bend lines and their angles"),
        _own("Sheet_kfactor"), sheet.edit_flat, sheet.ready),
    "FeatureFlow_Sheet_dxf": _Command(
        N("Save DXF"), N("Save the flat pattern for cutting, with a layer each for outline, cutouts "
                         "and bend lines"),
        _own("Sheet_dxf"), sheet.save_dxf, sheet.ready),
})
for _key in ("coincident", "concentric", "tangent", "parallel", "perpendicular", "lock",
             "distance", "angle", "width", "symmetric", "path"):
    _label, _pixmap = mates.TABLE[_key]
    COMMANDS["FeatureFlow_Mate_" + _key] = _Command(
        _label, _label, _pixmap, _apply_mate(_key), _mate_fits(_key))
for _key, (_label, _pixmap) in relations.TABLE.items():
    COMMANDS["FeatureFlow_Rel_" + _key] = _Command(
        _label, _label, _pixmap, _apply_relation(_key), _fits(_key))


def setup(workbench):
    """Register commands and menus. Called once from Workbench.Initialize."""
    Gui.addLanguagePath(os.path.join(os.path.dirname(__file__), "resources", "translations"))
    Gui.updateLocale()
    for name, cmd in COMMANDS.items():
        Gui.addCommand(name, cmd)
    for _key, title, groups in catalog.TABS:
        names = []
        for group in groups:
            if names:
                names.append("Separator")
            for item in group:
                for name in [i[0] for i in item[2]] if len(item) > 2 else [item[0]]:
                    if catalog.command(name) and name not in names:
                        names.append(name)
        workbench.appendMenu(["FeatureFlow", tr(title)], names)
    workbench.appendMenu(  # FreeCAD has these only in a toolbar that FeatureFlow hides
        ["FeatureFlow", tr("Structure")],
        ["Std_Part", "Std_Group", "Std_LinkActions", "Std_VarSet"])
    workbench.appendMenu("FeatureFlow", ["Separator", "FeatureFlow_NormalTo", "FeatureFlow_KeepReferences",
                                        "FeatureFlow_Options"])
