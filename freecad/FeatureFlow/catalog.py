# SPDX-License-Identifier: LGPL-2.1-or-later
"""What the command bar shows. Pure data plus on-demand command loading.

An item is (command, label) or (command, label, [(command, label), ...]) where
the list becomes a drop-down. Groups are separated by a line.
"""
import FreeCAD as App
import FreeCADGui as Gui


def tr(text):
    return App.Qt.translate("FeatureFlow", text)


def N(text):  # marks text for translation, see tools/translations.py
    return text


SKETCH = ("FeatureFlow_Sketch", N("Sketch"))
DIMENSION = ("Sketcher_Dimension", N("Smart Dimension"))
PLANE = (
    "PartDesign_Plane",
    N("Reference Geometry"),
    [
        ("PartDesign_Plane", N("Plane")),
        ("PartDesign_Line", N("Axis")),
        ("PartDesign_CoordinateSystem", N("Coordinate System")),
        ("PartDesign_Point", N("Point")),
    ],
)
SHEET_BASE = (
    "FeatureFlow_Sheet_base",
    N("Base Flange"),
    [
        ("FeatureFlow_Sheet_base", N("Base Flange")),
        ("FeatureFlow_Sheet_profile", N("Standard Profile")),
    ],
)
SHEET_FLANGE = (
    "FeatureFlow_Sheet_flange",
    N("Edge Flange"),
    [
        ("FeatureFlow_Sheet_flange", N("Edge Flange")),
        ("FeatureFlow_Sheet_extend", N("Extend Sheet")),
    ],
)
SHEET_CUT = (
    "FeatureFlow_Sheet_cut",
    N("Cutout"),
    [
        ("FeatureFlow_Sheet_cut", N("Cutout")),
        ("FeatureFlow_Sheet_wrap", N("Cutout over Bends")),
    ],
)
SHEET_CORNER = (
    "FeatureFlow_Sheet_corner",
    N("Corner Relief"),
    [
        ("FeatureFlow_Sheet_corner", N("Corner Relief")),
        ("FeatureFlow_Sheet_relief", N("Relief at a Corner")),
        ("FeatureFlow_Sheet_rip", N("Rip")),
        ("FeatureFlow_Sheet_round", N("Bend an Edge")),
    ],
)
SHEET_FLAT = (
    "FeatureFlow_Sheet_flat",
    N("Flat Pattern"),
    [
        ("FeatureFlow_Sheet_flat", N("Flat Pattern")),
        ("FeatureFlow_Sheet_kfactor", N("K-Factor and Bend Lines")),
    ],
)
CENTERS = (
    "FeatureFlow_CenterLines",
    N("Center Lines"),
    [
        ("FeatureFlow_CenterLines", N("All Holes")),
        ("TechDraw_ExtensionCircleCenterLines", N("Selected Circles")),
        ("TechDraw_2LineCenterLine", N("Between Two Lines")),
        ("TechDraw_2PointCenterLine", N("Between Two Points")),
        ("TechDraw_FaceCenterLine", N("Of a Face")),
    ],
)
PARTS_LIST = (
    "FeatureFlow_PartsList",
    N("Parts List"),
    [
        ("FeatureFlow_PartsList", N("Parts List")),
        ("TechDraw_Balloon", N("Balloon")),
    ],
)
NOTE = (
    "TechDraw_RichTextAnnotation",
    N("Note"),
    [
        ("TechDraw_RichTextAnnotation", N("Note")),
        ("TechDraw_SurfaceFinishSymbols", N("Surface Finish")),
        ("TechDraw_WeldSymbol", N("Weld Symbol")),
    ],
)
DRAW_DIMENSION = (
    "TechDraw_Dimension",
    N("Smart Dimension"),
    [
        ("TechDraw_Dimension", N("Smart Dimension")),
        ("FeatureFlow_ArrangeDimensions", N("Arrange Dimensions")),
        ("FeatureFlow_InterruptLines", N("Interrupt Lines")),
    ],
)
ORDINATE = (
    "FeatureFlow_Ordinate",
    N("Ordinate Dimensions"),
    [
        ("FeatureFlow_Ordinate", N("Ordinate Dimensions")),
        ("FeatureFlow_Baseline", N("Dimensions from an Edge")),
    ],
)
DRAWING = (
    "FeatureFlow_Drawing",
    N("Drawing from Model"),
    [
        ("FeatureFlow_Drawing", N("Drawing from Model")),
        ("TechDraw_PageDefault", N("Empty Sheet")),
        ("TechDraw_PageTemplate", N("Empty Sheet from Template")),
        ("FeatureFlow_DrawingStandard", N("Apply DIN EN ISO")),
    ],
)
LINE = (
    "Sketcher_CreatePolyline",
    N("Line"),
    [
        ("Sketcher_CreatePolyline", N("Line")),
        ("Sketcher_CreateLine", N("Single Line")),
    ],
)
RECTANGLE = (
    "Sketcher_CreateRectangle",
    N("Rectangle"),
    [
        ("Sketcher_CreateRectangle", N("Corner Rectangle")),
        ("Sketcher_CreateRectangle_Center", N("Center Rectangle")),
    ],
)
CIRCLE = (
    "Sketcher_CreateCircle",
    N("Circle"),
    [
        ("Sketcher_CreateCircle", N("Circle")),
        ("Sketcher_Create3PointCircle", N("Perimeter Circle")),
    ],
)
ARC = (
    "Sketcher_CreateArc",
    N("Arc"),
    [
        ("Sketcher_CreateArc", N("Centerpoint Arc")),
        ("Sketcher_Create3PointArc", N("3 Point Arc")),
    ],
)
TRIM = (
    "Sketcher_Trimming",
    N("Trim Entities"),
    [
        ("Sketcher_Trimming", N("Trim Entities")),
        ("Sketcher_Extend", N("Extend Entities")),
        ("Sketcher_Split", N("Split Entities")),
    ],
)
EXTRUDE = ("FeatureFlow_ExtrudeBoss", N("Extruded Boss"))
CUT = ("FeatureFlow_ExtrudeCut", N("Extruded Cut"))
FILLET = (
    "PartDesign_Fillet",
    N("Fillet"),
    [("PartDesign_Fillet", N("Fillet")), ("PartDesign_Chamfer", N("Chamfer"))],
)
RELATION = (
    "FeatureFlow_Relations",
    N("Add Relation"),
    [
        ("FeatureFlow_Rel_horizontal", N("Horizontal")),
        ("FeatureFlow_Rel_vertical", N("Vertical")),
        ("FeatureFlow_Rel_collinear", N("Collinear")),
        ("FeatureFlow_Rel_parallel", N("Parallel")),
        ("FeatureFlow_Rel_perpendicular", N("Perpendicular")),
        ("FeatureFlow_Rel_tangent", N("Tangent")),
        ("FeatureFlow_Rel_concentric", N("Concentric")),
        ("FeatureFlow_Rel_coradial", N("Coradial")),
        ("FeatureFlow_Rel_midpoint", N("Midpoint")),
        ("FeatureFlow_Rel_coincident", N("Coincident")),
        ("FeatureFlow_Rel_equal", N("Equal")),
        ("FeatureFlow_Rel_symmetric", N("Symmetric")),
        ("FeatureFlow_Rel_fix", N("Fix")),
    ],
)
MEASURE = ("Std_Measure", N("Measure"))
MATE = (
    "FeatureFlow_Mate",
    N("Mate"),
    [
        ("FeatureFlow_Mate_coincident", N("Coincident")),
        ("FeatureFlow_Mate_concentric", N("Concentric")),
        ("FeatureFlow_Mate_tangent", N("Tangent")),
        ("FeatureFlow_Mate_parallel", N("Parallel")),
        ("FeatureFlow_Mate_perpendicular", N("Perpendicular")),
        ("FeatureFlow_Mate_lock", N("Lock")),
        ("FeatureFlow_Mate_distance", N("Distance")),
        ("FeatureFlow_Mate_angle", N("Angle")),
        ("FeatureFlow_Mate_width", N("Width")),
        ("FeatureFlow_Mate_symmetric", N("Symmetric")),
        ("FeatureFlow_Mate_path", N("Path")),
        ("Assembly_CreateJointRevolute", N("Hinge")),
        ("Assembly_CreateJointSlider", N("Slider")),
        ("Assembly_CreateJointBall", N("Ball")),
        ("Assembly_CreateJointRackPinion", N("Rack and Pinion")),
        ("Assembly_CreateJointScrew", N("Screw")),
        ("Assembly_CreateJointGearBelt", N("Gear / Belt")),
    ],
)

SIM_RUN = ("FeatureFlow_Sim_run", N("Calculate"))
SIM_LOADS = [
    ("FeatureFlow_Sim_fixed", N("Fix")),
    ("FeatureFlow_Sim_force", N("Force")),
    ("FeatureFlow_Sim_pressure", N("Pressure")),
]
SIM_HEAT = [
    ("FeatureFlow_Sim_temperature", N("Temperature")),
    ("FeatureFlow_Sim_heat", N("Heating Power")),
    ("FeatureFlow_Sim_convection", N("Air or Liquid")),
]

ROBOT_MOVES = [
    ("FeatureFlow_Robot_ptp", N("Point (PTP)")),
    ("FeatureFlow_Robot_lin", N("Line (LIN)")),
    ("FeatureFlow_Robot_circ", N("Arc (CIRC)")),
]
ROBOT_RUN = ("FeatureFlow_Robot_run", N("Run Program"))

PRINT_CHECK = ("FeatureFlow_Print_check", N("Print Check"))
PRINT_TOUR = [
    ("FeatureFlow_Print_back", N("Previous Spot")),
    ("FeatureFlow_Print_next", N("Next Spot")),
    ("FeatureFlow_Print_fix", N("Repair")),
]

TABS = [
    (
        "features",
        N("Features"),
        [
            [SKETCH],
            [
                EXTRUDE,
                ("FeatureFlow_RevolveBoss", N("Revolved Boss")),
                ("PartDesign_AdditivePipe", N("Swept Boss")),
                ("PartDesign_AdditiveLoft", N("Lofted Boss")),
            ],
            [
                CUT,
                ("PartDesign_Hole", N("Hole Wizard")),
                ("FeatureFlow_RevolveCut", N("Revolved Cut")),
                ("PartDesign_SubtractivePipe", N("Swept Cut")),
                ("PartDesign_SubtractiveLoft", N("Lofted Cut")),
            ],
            [
                FILLET,
                (
                    "PartDesign_LinearPattern",
                    N("Linear Pattern"),
                    [
                        ("PartDesign_LinearPattern", N("Linear Pattern")),
                        ("PartDesign_PolarPattern", N("Circular Pattern")),
                        ("PartDesign_MultiTransform", N("Combined Pattern")),
                    ],
                ),
                ("PartDesign_Draft", N("Draft")),
                ("PartDesign_Thickness", N("Shell")),
                ("PartDesign_Mirrored", N("Mirror")),
            ],
            [PLANE, ("PartDesign_Boolean", N("Combine"))],
        ],
    ),
    (
        "sketch",
        N("Sketch"),
        [
            [SKETCH, DIMENSION],
            [
                LINE,
                RECTANGLE,
                CIRCLE,
                ARC,
                ("Sketcher_CreateSlot", N("Slot")),
                ("Sketcher_CreateBSpline", N("Spline")),
                ("Sketcher_CreateRegularPolygon", N("Polygon")),
                ("Sketcher_CreatePoint", N("Point")),
            ],
            [
                (
                    "Sketcher_CreateFillet",
                    N("Sketch Fillet"),
                    [
                        ("Sketcher_CreateFillet", N("Sketch Fillet")),
                        ("Sketcher_CreateChamfer", N("Sketch Chamfer")),
                    ],
                ),
                TRIM,
                ("Sketcher_Projection", N("Convert Entities")),
                ("Sketcher_Offset", N("Offset Entities")),
                ("Sketcher_Symmetry", N("Mirror Entities")),
                ("Sketcher_ToggleConstruction", N("Construction Geometry")),
            ],
            [
                RELATION,
            ],
            [EXTRUDE, CUT],
        ],
    ),
    (
        "surfaces",
        N("Surfaces"),
        [
            [
                ("Part_Extrude", N("Extruded Surface")),
                ("Part_Revolve", N("Revolved Surface")),
                ("Part_Sweep", N("Swept Surface")),
                ("Part_Loft", N("Lofted Surface")),
                ("Surface_GeomFillSurface", N("Boundary Surface")),
                ("Surface_Filling", N("Filled Surface")),
            ],
            [
                ("Surface_ExtendFace", N("Extend Surface")),
                ("Part_Offset", N("Offset Surface")),
                ("Part_Builder", N("Knit Surface")),
            ],
        ],
    ),
    (
        "evaluate",
        N("Evaluate"),
        [
            [
                MEASURE,
                ("Part_SectionCut", N("Section View")),
                ("Part_CheckGeometry", N("Check")),
                ("Inspection_VisualInspection", N("Deviation Analysis")),
            ],
            [PRINT_CHECK],
            [
                ("Std_DependencyGraph", N("Dependencies")),
                ("Spreadsheet_CreateSheet", N("Design Table")),
            ],
        ],
    ),
    (
        "sheet",
        N("Sheet Metal"),
        [
            [("FeatureFlow_Sheet_install", N("Install SheetMetal"))],
            [SKETCH, SHEET_BASE, ("FeatureFlow_Sheet_convert", N("Convert to Sheet Metal"))],
            [
                SHEET_FLANGE,
                ("FeatureFlow_Sheet_hem", N("Hem")),
                ("FeatureFlow_Sheet_tab", N("Tab")),
                ("FeatureFlow_Sheet_fold", N("Sketched Bend")),
            ],
            [SHEET_CUT, ("FeatureFlow_Sheet_form", N("Forming Tool")), SHEET_CORNER],
            [
                SHEET_FLAT,
                ("FeatureFlow_Sheet_dxf", N("Save DXF")),
                ("FeatureFlow_Drawing", N("Drawing from Model")),
            ],
        ],
    ),
    (
        "assembly",
        N("Assembly"),
        [
            [
                ("Assembly_CreateAssembly", N("New Assembly")),
                ("Assembly_InsertLink", N("Insert Components")),
                ("Assembly_InsertNewPart", N("New Part")),
            ],
            [MATE, ("Assembly_ToggleGrounded", N("Fix / Float"))],
            [
                ("Assembly_CreateView", N("Exploded View")),
                ("Assembly_CreateSimulation", N("Motion Study")),
                ("Assembly_CreateBom", N("Bill of Materials")),
                ("Assembly_SolveAssembly", N("Solve Mates")),
            ],
        ],
    ),
    (
        "drawing",
        N("Drawing"),
        [
            [
                DRAWING,
                ("TechDraw_View", N("Model View")),
                ("TechDraw_ProjectionGroup", N("Projected Views")),
                ("TechDraw_SectionView", N("Section View")),
                ("TechDraw_DetailView", N("Detail View")),
                ("TechDraw_BrokenView", N("Break View")),
            ],
            [
                DRAW_DIMENSION,
                ORDINATE,
                ("FeatureFlow_ModelItems", N("Model Dimensions")),
                CENTERS,
                PARTS_LIST,
            ],
            [
                NOTE,
                ("TechDraw_Hatch", N("Hatch")),
            ],
            [("FeatureFlow_ExportDXF", N("Export DXF"))],
        ],
    ),
    (
        "simulation",
        N("Simulation"),
        [
            [("FeatureFlow_Sim_study", N("New Study"))],
            SIM_LOADS,
            [("FeatureFlow_Sim_temperature", N("Heat"), SIM_HEAT),
             ("FeatureFlow_Sim_flow", N("Wind Tunnel"))],
            [
                SIM_RUN,
                ("FeatureFlow_Sim_stress", N("Stress")),
                ("FeatureFlow_Sim_move", N("Deflection")),
                ("FeatureFlow_Sim_safety", N("Safety Factor")),
            ],
            [
                ("FeatureFlow_Sim_keep", N("Keep Material")),
                ("FeatureFlow_Sim_optimize", N("Optimize Shape")),
                ("FeatureFlow_Sim_solid", N("Use as Body")),
                ("FeatureFlow_Sim_stl", N("Save STL")),
            ],
        ],
    ),
    (
        "robot",
        N("Robot"),
        [
            [("FeatureFlow_Robot_new", N("New Robot")), ("FeatureFlow_Robot_setup", N("Set Up")),
             ("FeatureFlow_Robot_camera", N("Camera"))],
            [("FeatureFlow_Robot_drag", N("Axes by Mouse"))],
            ROBOT_MOVES,
            [
                ("FeatureFlow_Robot_photo", N("Photo")),
                ("FeatureFlow_Robot_wait", N("Wait")),
                ("FeatureFlow_Robot_close", N("Close Gripper")),
                ("FeatureFlow_Robot_open", N("Open Gripper")),
            ],
            [ROBOT_RUN, ("FeatureFlow_Robot_home", N("Home Position"))],
            [
                ("FeatureFlow_Robot_cell", N("Stacking Cell")),
                ("FeatureFlow_Robot_belt", N("Conveyor Belt")),
                ("FeatureFlow_Robot_light", N("Light Barrier")),
                ("FeatureFlow_Robot_stand", N("Camera on a Stand")),
                ("FeatureFlow_Robot_carrier", N("Carrier")),
                ("FeatureFlow_Robot_cover", N("Cover over a Belt")),
                ("FeatureFlow_Robot_resize", N("Change Sizes")),
            ],
        ],
    ),
    (
        "print",
        N("3D Print"),
        [
            [PRINT_CHECK],
            PRINT_TOUR,
            [("FeatureFlow_Print_better", N("Best Position")),
             ("FeatureFlow_Print_face", N("Face on the Bed"))],
            [("FeatureFlow_Print_save", N("Save for Slicer"))],
        ],
    ),
]

# The bar that the S key opens at the pointer, by context.
SHORTCUT_BAR = {
    "print": [PRINT_CHECK] + PRINT_TOUR + [("FeatureFlow_Print_face", N("Face on the Bed"))],
    "sheet": [SKETCH, SHEET_BASE, SHEET_FLANGE, ("FeatureFlow_Sheet_hem", N("Hem")), SHEET_CUT,
              SHEET_FLAT, MEASURE],
    "robot": ROBOT_MOVES + [ROBOT_RUN, ("FeatureFlow_Robot_home", N("Home Position"))],
    "simulation": SIM_LOADS + [SIM_RUN, ("FeatureFlow_Sim_optimize", N("Optimize Shape"))],
    "sketch": [
        SKETCH, LINE, RECTANGLE, CIRCLE, ARC, DIMENSION, RELATION, TRIM,
        ("Sketcher_ToggleConstruction", N("Construction Geometry")),
        EXTRUDE, CUT,
    ],
    "features": [SKETCH, EXTRUDE, CUT, FILLET, PLANE, MEASURE],
    "assembly": [
        ("Assembly_InsertLink", N("Insert Components")), MATE,
        ("Assembly_ToggleGrounded", N("Fix / Float")), MEASURE,
    ],
    "drawing": [
        ("TechDraw_View", N("Model View")),
        ("TechDraw_ProjectionGroup", N("Projected Views")),
        ("TechDraw_SectionView", N("Section View")),
        ("TechDraw_Dimension", N("Smart Dimension")),
        ("FeatureFlow_ModelItems", N("Model Dimensions")),
        ("FeatureFlow_CenterLines", N("Center Lines")),
        ("TechDraw_RichTextAnnotation", N("Note")),
        ("Std_ViewFitAll", N("Zoom to Fit")),
    ],
}

# (command, label, key shown); the keys are handled in keys.py
VIEWS = [
    ("Std_ViewFront", N("Front"), "Ctrl+1"),
    ("Std_ViewRear", N("Back"), "Ctrl+2"),
    ("Std_ViewLeft", N("Left"), "Ctrl+3"),
    ("Std_ViewRight", N("Right"), "Ctrl+4"),
    ("Std_ViewTop", N("Top"), "Ctrl+5"),
    ("Std_ViewBottom", N("Bottom"), "Ctrl+6"),
    ("Std_ViewIsometric", N("Isometric"), "Ctrl+7"),
    ("FeatureFlow_NormalTo", N("Normal To"), "Ctrl+8"),
]

# Importing these registers their commands without switching the workbench.
_MODULES = {
    "Sketcher": ["SketcherGui"],
    "PartDesign": ["PartDesignGui"],
    "Part": ["PartGui"],
    "Surface": ["SurfaceGui"],
    "Inspection": ["InspectionGui"],
    "Spreadsheet": ["SpreadsheetGui"],
    "TechDraw": ["TechDrawGui"],
    "FEM": ["FemGui"],  # for its icons
    "Assembly": [
        "AssemblyGui", "Assembly_rc", "CommandCreateAssembly", "CommandInsertLink",
        "CommandInsertNewPart", "CommandCreateJoint", "CommandSolveAssembly",
        "CommandCreateView", "CommandCreateSimulation", "CommandCreateBom",
    ],
}
_loaded = set()


def load(prefix):
    if prefix in _MODULES and prefix not in _loaded:
        _loaded.add(prefix)
        for module in _MODULES[prefix]:
            try:
                __import__(module)
            except ImportError as err:
                App.Console.PrintWarning(f"FeatureFlow: {module}: {err}\n")
        if prefix == "Assembly":
            Gui.addIconPath(":/icons")


def command(name):
    """Return the FreeCAD command, loading its module first; None if missing."""
    load(name.split("_")[0])
    return Gui.Command.get(name)
