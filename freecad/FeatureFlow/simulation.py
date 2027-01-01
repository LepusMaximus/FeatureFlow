# SPDX-License-Identifier: LGPL-2.1-or-later
"""Simulation studies: strength, vibration, loads over time, heat, flow, and where material can go.

A study is an ordinary FEM analysis of FreeCAD with its material, supports and loads, so
the FEM workbench can open it too. For an assembly, the parts are joined where they touch;
its supports and loads keep the faces of the parts in FACES, because the joined body is
made anew when the assembly changes. The calculation runs in a program of its own (see the
solver folder), which uses the Gmsh and CalculiX that come with FreeCAD.
"""
import hashlib
import json
import math
import os
import shutil
import tempfile

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import drawing, workflow
from .catalog import N, tr

V = App.Vector
PART, KEEP = "FeatureFlowPart", "FeatureFlowKeep"
AXIS, FLIP = "FeatureFlowAxis", "FeatureFlowFlip"
KIND = "FeatureFlowResult"  # "part", "shape" or the kind of study
STUDY, LARGE = "FeatureFlowStudy", "FeatureFlowLarge"
CURVE, LENGTH, HERTZ = "FeatureFlowCurve", "FeatureFlowLength", "FeatureFlowHertz"
DAMPING, DURATION = "FeatureFlowDamping", "FeatureFlowDuration"
WARMING, WARM_TIME = "FeatureFlowWarming", "FeatureFlowWarmTime"
FACES, GEOMETRY, POWER = "FeatureFlowFaces", "FeatureFlowGeometry", "FeatureFlowPower"
DRIVES, GRAVITY, SPAN = "FeatureFlowDrives", "FeatureFlowGravity", "FeatureFlowSpan"
COLLIDE, FRICTION, BOUNCE = "FeatureFlowCollide", "FeatureFlowFriction", "FeatureFlowBounce"
CONTACT, GLUED, BENT = "FeatureFlowContact", "FeatureFlowGlued", "FeatureFlowBent"
FLUID, INSIDE, WIND = "FeatureFlowFluid", "FeatureFlowInside", "FeatureFlowWind"
RATE, BY_RATE = "FeatureFlowRate", "FeatureFlowByRate"
INLET, OUTLET, TOWARDS = "FeatureFlowInlet", "FeatureFlowOutlet", "FeatureFlowTowards"
RULES, GAP = "FeatureFlowRules", "FeatureFlowGap"
SIZE, ROUND = "FeatureFlowSize", "FeatureFlowRound"
FINER, REFINE = "FeatureFlowFiner", "FeatureFlowRefine"
OPTIONS = {  # property: (type, value of a new study); times in ms for LENGTH and DURATION
    STUDY: ("String", "static"), LARGE: ("Bool", False), CURVE: ("String", "step"),
    LENGTH: ("Float", 10.), HERTZ: ("Float", 50.), DAMPING: ("Float", .02),
    DURATION: ("Float", 0.), WARMING: ("Bool", False), WARM_TIME: ("Float", 600.),
    DRIVES: ("StringList", []), GRAVITY: ("String", "-z"), SPAN: ("Float", 2.),
    COLLIDE: ("Bool", True), FRICTION: ("Float", .15), BOUNCE: ("Float", .3),
    CONTACT: ("Bool", False), GLUED: ("StringList", []), BENT: ("Bool", False),
    FLUID: ("String", "air"), INSIDE: ("Bool", False), WIND: ("Float", 10.),
    TOWARDS: ("String", "x"), RATE: ("Float", 10.), BY_RATE: ("Bool", False),
    INLET: ("StringList", []), OUTLET: ("StringList", []),
    RULES: ("StringList", []), GAP: ("Float", 0.), SIZE: ("Float", 0.), ROUND: ("Float", 14.),
    FINER: ("StringList", []), REFINE: ("Bool", False)}
STUDIES = {"static": N("Static"), "frequency": N("Frequency"), "buckling": N("Buckling"),
           "dynamic": N("Dynamic"), "heat": N("Heat"), "motion": N("Motion"), "flow": N("Wind Tunnel")}
CURVES = {"step": N("Suddenly, then constant"), "ramp": N("Rising evenly"),
          "pulse": N("Shock"), "sine": N("Vibration")}
MODES = 6
ROOM = 20.  # temperature in degrees Celsius at the start, where nothing is strained
SHARE, FINE = "FeatureFlowShare", "FeatureFlowFine"
OWN = "FeatureFlowMaterial"

# key: (name, Young's modulus MPa, Poisson, density kg/m3, yield strength MPa,
#       conductivity W/(m K), expansion 1e-6/K, specific heat J/(kg K)); usual values
MATERIALS = {
    "s235": (N("Steel S235"), 210000, .3, 7850, 235, 50, 12, 470),
    "s355": (N("Steel S355"), 210000, .3, 7850, 355, 50, 12, 470),
    "c45": (N("Steel C45, normalized"), 210000, .3, 7850, 305, 48, 11.7, 470),
    "42crmo4": (N("Steel 42CrMo4, tempered"), 210000, .3, 7850, 650, 43, 11.5, 470),
    "1.4301": (N("Stainless steel 1.4301"), 200000, .3, 7900, 210, 15, 16, 500),
    "gjs400": (N("Cast iron GJS-400-15"), 169000, .275, 7100, 250, 36, 12.5, 515),
    "6060": (N("Aluminum 6060 T66"), 70000, .33, 2700, 150, 200, 23.4, 900),
    "6082": (N("Aluminum 6082 T6"), 70000, .33, 2700, 250, 170, 23.4, 900),
    "7075": (N("Aluminum 7075 T6"), 71000, .33, 2800, 460, 130, 23.4, 860),
    "tial6v4": (N("Titanium Ti-6Al-4V"), 114000, .34, 4430, 830, 6.7, 8.6, 560),
    "pom": (N("Plastic POM"), 2800, .35, 1410, 65, .31, 110, 1470),
    "abs": (N("Plastic ABS"), 2100, .37, 1050, 40, .17, 95, 1400),
    "petg": (N("Plastic PETG"), 2000, .38, 1270, 45, .2, 68, 1200),
    "pla": (N("Plastic PLA"), 3300, .35, 1240, 45, .13, 68, 1800),
}
# Tensile strength in MPa and how far the material stretches evenly before it narrows; usual
# values. Beyond the yield strength the stress rises towards this point. Materials that are
# not listed yield without getting stronger.
TOUGH = {"s235": (360, .15), "s355": (470, .13), "c45": (580, .1), "42crmo4": (900, .07),
         "1.4301": (520, .35), "gjs400": (400, .1), "6060": (195, .06), "6082": (290, .06),
         "7075": (525, .06), "tial6v4": (900, .06)}
FINENESS = {  # factor on the element size, cells and steps of the optimization
    "fast": (1.7, 14000, 30), "normal": (1.0, 40000, 40), "fine": (.6, 110000, 50)}

TITLE = N("Set here:")
TABLE = {
    "fixed": (N("Fix"), "FEM_ConstraintFixed"),
    "slide": (N("Sliding Support"), "FEM_ConstraintDisplacement"),
    "round": (N("Bearing"), "FEM_ConstraintPlaneRotation"),
    "elastic": (N("Elastic Support"), "FEM_ConstraintSpring"),
    "shift": (N("Given Movement"), "FEM_ConstraintDisplacement"),
    "force": (N("Force"), "FEM_ConstraintForce"),
    "pressure": (N("Pressure"), "FEM_ConstraintPressure"),
    "torque": (N("Torque"), "FEM_ConstraintRigidBody"),
    "bearing": (N("Bearing Load"), "FEM_ConstraintBearing"),
    "remote": (N("Remote Force"), "FEM_ConstraintRigidBody"),
    "weight": (N("Weight"), "FEM_ConstraintSelfWeight"),
    "spin": (N("Rotation"), "FEM_ConstraintCentrif"),
    "temperature": (N("Temperature"), "FEM_ConstraintTemperature"),
    "heat": (N("Heating Power"), "FEM_ConstraintHeatflux"),
    "convection": (N("Air or Liquid"), "FEM_ConstraintHeatflux"),
    "radiation": (N("Radiation"), "FEM_ConstraintHeatflux"),
    "source": (N("Heat Source Inside"), "FEM_ConstraintBodyHeatSource"),
    "keep": (N("Keep Material"), "Part_Box_Parametric"),
    "finer": (N("Finer Mesh"), "FEM_MeshRegion"),
    "inlet": (N("Inlet"), "FEM_ConstraintFluidBoundary"),
    "outlet": (N("Outlet"), "FEM_ConstraintFluidBoundary"),
}
UNITS = {"force": "N", "pressure": "MPa", "temperature": "°C", "heat": "W",
         "convection": "W/(m²·K)", "torque": "N·m", "bearing": "N", "weight": "m/s²",
         "spin": "1/min", "elastic": "N/mm³", "radiation": "", "source": "W"}
START = {"force": 1000., "pressure": 1., "temperature": 100., "heat": 10., "convection": 10.,
         "torque": 10., "bearing": 1000., "weight": 9.81, "spin": 3000., "elastic": 100.,
         "radiation": .8, "source": 10.}
EDITABLE = tuple(UNITS)
SUPPORTS = ("fixed", "slide", "round", "elastic", "shift")
THERMAL = ("temperature", "heat", "convection", "radiation", "source")
MECHANICAL = ("force", "pressure", "torque", "bearing", "remote", "weight", "spin")
LOADS = {"static": MECHANICAL, "dynamic": MECHANICAL, "buckling": MECHANICAL, "frequency": (),
         "heat": THERMAL + MECHANICAL, "motion": ("force",), "flow": ()}
_TYPES = {"Fem::ConstraintFixed": "fixed", "Fem::ConstraintForce": "force",
          "Fem::ConstraintPressure": "pressure", "Fem::ConstraintTemperature": "temperature",
          "Fem::ConstraintHeatflux": "heat", "Fem::ConstraintDisplacement": "shift",
          "Fem::ConstraintSpring": "elastic", "Fem::ConstraintRigidBody": "remote"}
_PYTHON = {"Fem::ConstraintSelfWeight": "weight", "Fem::ConstraintCentrif": "spin",
           "Fem::ConstraintBodyHeatSource": "source"}


def kind_of(obj):
    """The key in TABLE of a support or load, or None. Also for those made in the FEM workbench."""
    own = getattr(obj, "FeatureFlowSort", "")
    if own:
        return own
    kind = _TYPES.get(obj.TypeId) or _PYTHON.get(getattr(getattr(obj, "Proxy", None), "Type", ""))
    if kind == "heat":
        return {"Convection": "convection", "Radiation": "radiation"}.get(obj.ConstraintType, kind)
    return kind


def _setup():
    from . import femsetup  # needs this module itself

    return femsetup


def _motion():
    from . import motion  # needs this module itself

    return motion


def _flow():
    from . import flow  # needs this module itself

    return flow


def _fem():
    """FreeCAD's FEM modules; loading them takes a moment, so only when needed."""
    import FemGui
    import ObjectsFem

    return ObjectsFem, FemGui


def _add(obj, kind, name, value=None):
    if name not in obj.PropertiesList:
        obj.addProperty("App::Property" + kind, name, "FeatureFlow")
        obj.setEditorMode(name, 1)
    if value is not None:
        setattr(obj, name, value)


# --- the study --------------------------------------------------------------------------

def study(doc=None):
    """The study of the document, or None."""
    doc = doc or App.ActiveDocument
    for obj in doc.Objects if doc else ():
        if PART in obj.PropertiesList and getattr(obj, PART) is not None:
            return obj
    return None


def activate(target=None):
    """Makes the study the one that FreeCAD's own FEM tools work on."""
    target = target or study()
    if target is not None:
        gui = _fem()[1]
        if gui.getActiveAnalysis() != target:
            gui.setActiveAnalysis(target)


def part(target):
    return getattr(target, PART)


def option(target, name):
    """A setting of the study; studies of earlier versions do not have all of them."""
    found = getattr(target, name, OPTIONS[name][1]) if name in OPTIONS else getattr(target, name)
    return list(found) if isinstance(found, (list, tuple)) else found


def study_kind(target):
    return option(target, STUDY)


def result_kind(target):
    """The kind of result that the study's calculation makes."""
    kind = study_kind(target)
    return "part" if kind == "static" else kind


def _solid(obj):
    shape = workflow.shape(obj)
    return shape is not None and len(shape.Solids) == 1


def is_assembly(obj):
    return obj is not None and obj.isDerivedFrom("Assembly::AssemblyObject")


def members(target):
    """[(object, shape)] of what is calculated, in the coordinates of the study's part."""
    return _members(part(target))


def _members(owner):
    import Part

    if not is_assembly(owner):
        return [(owner, owner.Shape)]
    found = []
    for _source, items in drawing.components(owner):
        for item in items:
            shape = Part.getShape(owner, item.Name + ".", transform=False)
            if shape.Solids:
                found.append((item, shape))
    return found


def locate(owner, obj, sub):
    """The name of the face selected on the study's part or assembly.

    None if something else is selected, an empty text for the part as a whole.
    """
    if not is_assembly(owner):
        found, face = whole(obj, sub)
        return face if found == owner else None
    names = sub.split(".")
    path = [obj.Name] + names[:-1]
    item = next((o for o, _s in _members(owner) if o.Name in path), None)
    if item is None:
        return None
    if not names[-1].startswith("Face"):
        return ""
    at = names[path.index(item.Name):]  # below the component, perhaps by way of a feature
    try:
        wanted = item.getSubObject(".".join(at))
    except Exception:
        return ""
    shape = next(s for o, s in _members(owner) if o == item)
    for i, face in enumerate(shape.Faces, 1):
        if _same(face, wanted):
            return f"{item.Name}.Face{i}"
    return ""


def _same(face, wanted):
    return (abs(face.Area - wanted.Area) < 1e-6 * wanted.Area
            and (face.CenterOfMass - wanted.CenterOfMass).Length < 1e-5)


def whole(obj, sub):
    """(part, face name) for something selected; the face name may be empty."""
    names = sub.split(".")
    path = [obj]
    for name in names[:-1]:
        child = next((o for o in path[-1].OutList + obj.Document.Objects if o.Name == name), None)
        if child is None:
            break
        path.append(child)
    face = names[-1] if names[-1].startswith("Face") else ""
    owner = next((o for o in path if o.TypeId == "PartDesign::Body"), path[-1])
    if owner is path[-1] and hasattr(owner, "getParentGeoFeatureGroup"):
        group = owner.getParentGeoFeatureGroup()
        if group is not None and group.TypeId == "PartDesign::Body":
            owner = group
    if face and path[-1] is not owner and path[-1] is not getattr(owner, "Tip", None):
        face = _same_face(owner, path[-1], face)
    return owner, face


def _same_face(owner, feature, name):
    """The face of the finished part that an earlier feature's face still is."""
    try:
        wanted = feature.Shape.getElement(name)
    except Exception:
        return ""
    for i, face in enumerate(owner.Shape.Faces, 1):
        if _same(face, wanted):
            return f"Face{i}"
    return ""


def candidates(doc=None):
    """What can be calculated: what is selected, else assemblies, else parts to be seen."""
    doc = doc or App.ActiveDocument
    if doc is None:
        return []
    for item in Gui.Selection.getSelectionEx("", 0):
        if is_assembly(item.Object):
            return [item.Object] if _members(item.Object) else []
        for sub in item.SubElementNames or ("",):
            owner, _face = whole(item.Object, sub)
            if _solid(owner):
                return [owner]
    found = [o for o in doc.Objects if is_assembly(o) and o.Visibility and _members(o)]
    # An assembly within another one is a part of it.
    found = [o for o in found if not any(o in other.Group for other in found)]
    if found:
        return found
    for obj in doc.Objects:
        if (_solid(obj) and obj.ViewObject and obj.ViewObject.Visibility
                and (obj.TypeId == "PartDesign::Body" or (
                    obj.isDerivedFrom("Part::Feature")
                    and not obj.isDerivedFrom("PartDesign::Feature")))):
            found.append(obj)
    return found


def _undoable(doc, title, action):
    doc.openTransaction(title)
    try:
        result = action()
    except Exception:
        doc.abortTransaction()
        raise
    doc.commitTransaction()
    doc.recompute()
    return result


def create(obj):
    """A new study for a part, with steel to begin with."""
    objects_fem, fem_gui = _fem()
    doc = obj.Document

    def make():
        new = objects_fem.makeAnalysis(doc, "Simulation")
        new.Label = tr("Simulation")
        _add(new, "Link", PART, obj)
        _add(new, "LinkSubList", KEEP)
        _add(new, "Float", SHARE, .4)
        _add(new, "String", FINE, "normal")
        for name, (kind, value) in OPTIONS.items():
            _add(new, kind, name, value)
        material = objects_fem.makeMaterialSolid(doc, "Material")
        new.addObject(material)
        _add(material, "String", OWN)
        _put_material(material, "s235", *MATERIALS["s235"])
        return new

    new = _undoable(doc, tr("New Study"), make)
    fem_gui.setActiveAnalysis(new)
    return new


def set_option(target, name, value):
    if option(target, name) != value:
        _undoable(target.Document, tr("Simulation"), lambda: (
            _add(target, OPTIONS[name][0], name, value) if name in OPTIONS
            else setattr(target, name, value)))


# --- material ---------------------------------------------------------------------------

def _material(target, item=None):
    """The material object of a component, or the one for all parts without their own."""
    found = [o for o in target.Group if o.isDerivedFrom("App::MaterialObject")]
    return next((o for o in found if [r[0] for r in o.References] == ([item] if item else [])),
                None)


def _put_material(obj, key, name, young, poisson, density, strength, conductivity, expansion,
                  capacity):
    data = dict(obj.Material)
    data.update({"Name": tr(name), "YoungsModulus": f"{young} MPa",
                 "PoissonRatio": str(poisson), "Density": f"{density} kg/m^3",
                 "YieldStrength": f"{strength} MPa",
                 "ThermalConductivity": f"{conductivity} W/m/K",
                 "ThermalExpansionCoefficient": f"{expansion} µm/m/K",
                 "SpecificHeat": f"{capacity} J/kg/K"})
    obj.Material = data
    obj.Label = tr(name)
    setattr(obj, OWN, key)


def set_material(target, key, values=None, item=None):
    """key from MATERIALS, or "own" with (name, modulus, ...) as in there.

    For one component of an assembly, or for all of them.
    """
    def change():
        if item is None:
            for other, _shape in members(target):
                own = _material(target, other)
                if own is not None:
                    target.Document.removeObject(own.Name)
        obj = _material(target, item)
        if obj is None:
            obj = _fem()[0].makeMaterialSolid(target.Document, "Material")
            target.addObject(obj)
            _add(obj, "String", OWN)
            obj.References = [(item, "Solid1")]
        _put_material(obj, key, *(values or MATERIALS[key]))

    _undoable(target.Document, tr("Material"), change)


def material(target, item=None):
    """The properties of the study's material, or of one component's."""
    obj = (_material(target, item) if item else None) or _material(target)
    if obj is None:
        return None
    data, key = obj.Material, getattr(obj, OWN, "")
    usual = MATERIALS.get(key, (0,) * 8)

    def number(name, unit, default):
        try:
            return float(App.Units.Quantity(data[name]).getValueAs(unit)) or default
        except Exception:
            return default

    try:
        poisson = float(data.get("PoissonRatio", ".3"))
    except ValueError:
        poisson = .3
    return {"key": key, "name": data.get("Name", obj.Label),
            "young": number("YoungsModulus", "MPa", 0.), "poisson": poisson,
            "density": number("Density", "kg/m^3", 0.),
            "strength": number("YieldStrength", "MPa", 0.),
            "conductivity": number("ThermalConductivity", "W/m/K", usual[5]),
            "expansion": number("ThermalExpansionCoefficient", "µm/m/K", usual[6]),
            "capacity": number("SpecificHeat", "J/kg/K", usual[7])}


# --- supports and loads -------------------------------------------------------------------

def conditions(target, kind=None):
    """(object, kind) of the supports and loads in the order they were made."""
    found = [(o, kind_of(o)) for o in target.Group]
    return [(o, k) for o, k in found if k and kind in (None, k)]


def active(target, kind=None):
    """Those that count in the chosen kind of study."""
    chosen = study_kind(target)
    kinds = (() if chosen in ("motion", "flow") else SUPPORTS) + LOADS[chosen]
    return [(o, k) for o, k in conditions(target, kind) if k in kinds]


def faces(obj):
    """Names of the faces a support or load acts on; with the component in an assembly."""
    if FACES in obj.PropertiesList:
        return list(getattr(obj, FACES))
    if kind_of(obj) in _setup().WITHOUT_FACES:
        return []
    return [n for _o, names in obj.References for n in names if n.startswith("Face")]


def kept_faces(target):
    return [n for _o, names in getattr(target, KEEP) or () for n in names]


def get_face(target, name):
    """The face as a shape in the coordinates of the study's part."""
    *item, face = name.split(".")
    for obj, shape in members(target):
        if not item or obj.Name == item[0]:
            return shape.getElement(face)
    raise ValueError(name)


def _joined_faces(target, shape, names):
    """Numbers of the joined body's faces that lie on these faces of the parts."""
    import Part

    found = []
    for name in names:
        face = get_face(target, name)
        box = face.BoundBox
        box.enlarge(1e-3)
        for i, own in enumerate(shape.Faces, 1):
            if i not in found and box.isInside(own.BoundBox.Center) and face.distToShape(
                    Part.Vertex(_inside(own)))[0] < 1e-3:
                found.append(i)
    return found


def _inside(face):
    """A point of a face away from its edges."""
    u0, u1, v0, v1 = face.ParameterRange
    for s, t in ((.5, .5), (.3, .4), (.7, .6), (.2, .8), (.8, .2), (.1, .1), (.9, .9)):
        u, v = u0 + (u1 - u0) * s, v0 + (v1 - v0) * t
        if face.isPartOfDomain(u, v):
            return face.valueAt(u, v)
    points, triangles = face.tessellate(.1)
    a, b, c = (points[i] for i in triangles[0])
    return (a + b + c) / 3


def join(target):
    """(joined body, number of the member for each of its solids) of an assembly.

    Parts share their faces where they touch, so the mesh holds them together there.
    """
    import Part

    shapes = [s for _o, s in members(target)]
    if len(shapes) == 1:
        solids = shapes[0].Solids
        return Part.makeCompound(solids), [0] * len(solids)
    solids = shapes[0].generalFuse(shapes[1:], 1e-4)[0].Solids
    return Part.makeCompound(solids), [_member_of(solid, shapes) for solid in solids]


def _member_of(solid, shapes):
    """Number of the first shape that this piece was part of."""
    depth = 1e-3
    for face in solid.Faces:
        point = _inside(face)
        normal = face.normalAt(*face.Surface.parameter(point))
        for way in (-1, 1):
            at = point + normal * way * depth
            if solid.isInside(at, 1e-6, False):
                for number, shape in enumerate(shapes):
                    if shape.isInside(at, 1e-6, False):
                        return number
    raise ValueError(tr("The parts could not be joined."))


_near = {}


def touching(target):
    """Pairs (name, name) of the components that touch each other."""
    items, mark = members(target), _geometry_mark(target)
    if _near.get("mark") != mark:
        found = []
        for k, (one, shape) in enumerate(items):
            box = shape.BoundBox
            box.enlarge(1e-3)
            found += [(one.Name, other.Name) for other, near in items[k + 1:]
                      if box.intersect(near.BoundBox) and shape.distToShape(near)[0] < 1e-3]
        _near.update(mark=mark, pairs=found)
    return _near["pairs"]


def _curve(data):
    """Stress over plastic strain: from the yield strength to the tensile strength."""
    start = data["strength"]
    top, stretch = TOUGH.get(data["key"], (0, 0))
    if top * (1 + stretch) <= start:
        return [(start, 0.), (start * 1.01, .2)]
    return [(start, 0.), (top * (1 + stretch), math.log(1 + stretch))]


def _geometry(target):
    """The hidden joined body that carries the symbols of an assembly's loads."""
    mark = _geometry_mark(target)
    obj = getattr(target, GEOMETRY, None)
    if obj is None:
        obj = target.Document.addObject("Part::Feature", "SimulationBody")
        _add(obj, "String", "Signature")
        _add(target, "Link", GEOMETRY, obj)
        obj.Label = tr("Joined Parts")
        if obj.ViewObject:
            obj.ViewObject.Visibility = False
            obj.ViewObject.ShowInTree = False
    if obj.Signature != mark:
        others = conditions(target)
        for other, _kind in others:
            other.References = []
        obj.Shape = join(target)[0]
        obj.Placement = part(target).Placement
        obj.Signature = mark
        for other, _kind in others:
            try:
                _refer(target, other, faces(other))
            except Exception:  # its component is gone; missing() tells it
                pass
    return obj


def _refer(target, obj, names):
    """Puts a support or load on these faces."""
    if not names:
        return
    if not is_assembly(part(target)):
        obj.References = [(part(target), n) for n in names]
        return
    _add(obj, "StringList", FACES, names)
    body = _geometry(target)
    shape = body.Shape.copy()
    shape.Placement = App.Placement()
    obj.References = [(body, f"Face{i}") for i in _joined_faces(target, shape, names)]


def settle(target):
    """Puts the symbols of an assembly's loads where its parts are now."""
    body = getattr(target, GEOMETRY, None)
    if body is None or body.Signature == _geometry_mark(target):
        return
    _geometry(target)
    target.Document.recompute()


def _inward(target, names):
    """The mean direction into the material at these faces; None for a full hole."""
    total, area = V(), 0
    for name in names:
        face = get_face(target, name)
        points, triangles = face.tessellate(.1)
        for a, b, c in triangles:
            cross = (points[b] - points[a]).cross(points[c] - points[a])
            total += cross
            area += cross.Length
    if area < 1e-12 or total.Length < .05 * area:
        return None
    return total.multiply(-1 / total.Length)


def direction(target, obj):
    axis = getattr(obj, AXIS, "") or "normal"
    way = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}.get(axis)
    if axis == "normal" and not hasattr(obj, AXIS) and hasattr(obj, "DirectionVector"):
        return V(obj.DirectionVector)  # made with FreeCAD's own tool, which knows an edge
    if way is None:
        try:
            way = _inward(target, faces(obj))
        except Exception:  # a face is gone after a change of the model
            way = None
        way = way or V(0, 0, -1)
    return way * (-1 if getattr(obj, FLIP, False) else 1)


def show_directions(target):
    """Turns the arrows; FreeCAD resets them when the face moves."""
    for obj, kind in conditions(target):
        if kind not in ("force", "bearing"):
            continue
        way = direction(target, obj)
        if (obj.DirectionVector - way).Length > 1e-6:
            obj.DirectionVector = way


def value(obj):
    """The number of a load in the unit of UNITS."""
    kind = kind_of(obj)
    if kind == "force":
        return float(obj.Force.getValueAs("N"))
    if kind == "temperature":
        return round(float(obj.Temperature.getValueAs("K")) - 273.15, 6)
    if kind == "heat":
        return getattr(obj, POWER, 0.)
    if kind == "convection":
        return float(obj.FilmCoef.getValueAs("W/m^2/K"))
    if kind != "pressure":
        return _setup().number(obj)
    return float(obj.Pressure.getValueAs("MPa")) * (-1 if obj.Reversed else 1)


def ambient(obj):
    """Temperature of the air or liquid at a face."""
    return round(float(obj.AmbientTemp.getValueAs("K")) - 273.15, 6)


def _put(target, obj, number):
    kind = kind_of(obj)
    if kind == "force":
        obj.Force = f"{abs(number)} N"
    elif kind == "pressure":
        obj.Pressure = f"{abs(number)} MPa"
        obj.Reversed = number < 0  # it pulls
    elif kind == "temperature":
        obj.Temperature = f"{max(number, -273.15) + 273.15} K"
    elif kind == "convection":
        obj.FilmCoef = f"{abs(number)} W/m^2/K"
    elif kind != "heat":
        _setup().put(target, obj, number)
    else:
        _add(obj, "Float", POWER, number)
        area = sum(get_face(target, n).Area for n in faces(obj)) * 1e-6
        obj.DFlux = f"{number / area} W/m^2"  # what the FEM workbench reads


def set_value(target, obj, number):
    def change():
        turned = kind_of(obj) in ("force", "torque", "bearing") and number < 0
        if turned:
            _add(obj, "Bool", FLIP, not getattr(obj, FLIP, False))
        _put(target, obj, abs(number) if turned else number)

    _undoable(target.Document, tr(TABLE[kind_of(obj)][0]), change)
    show_directions(target)


def set_ambient(target, obj, number):
    def change():
        obj.AmbientTemp = f"{max(number, -273.15) + 273.15} K"

    _undoable(target.Document, tr(TABLE["convection"][0]), change)


def set_direction(target, obj, axis=None, flip=None):
    def change():
        if axis is not None:
            _add(obj, "String", AXIS, axis)
        if flip is not None:
            _add(obj, "Bool", FLIP, flip)
        if kind_of(obj) == "torque":
            _setup().mirror(target, obj)
        else:
            obj.DirectionVector = direction(target, obj)

    _undoable(target.Document, tr(TABLE[kind_of(obj)][0]), change)
    show_directions(target)


_numbered = ("force", "pressure", "temperature", "heat", "convection")


def add(target, kind, names, number=None):
    """A support or load on faces. Returns its object."""
    objects_fem, _gui = _fem()
    doc, owner = target.Document, part(target)

    def make():
        if kind == "keep":
            now = kept_faces(target)
            setattr(target, KEEP, [(owner, n) for n in now + [n for n in names if n not in now]])
            return target
        if kind == "weight" and conditions(target, "weight"):
            raise ValueError(tr("The weight is already there."))
        # A face is either held or loaded, and has a temperature or takes up heat.
        for obj, other in conditions(target):
            onto = ("force", "pressure", "torque", "bearing", "remote")
            if ((kind == "fixed" and other in onto + SUPPORTS[1:])
                    or (other == "fixed" and kind in onto + SUPPORTS[1:])
                    or (kind == other and kind in SUPPORTS)
                    or (kind == "temperature" and other in THERMAL[:4])
                    or (other == "temperature" and kind in THERMAL[:4])):
                _take_faces(target, obj, names)
        if kind == "fixed":
            present = conditions(target, "fixed")
            if present:
                obj = present[0][0]
                held = faces(obj)
                _refer(target, obj, held + [n for n in names if n not in held])
                return obj
            obj = objects_fem.makeConstraintFixed(doc, "Fixed")
        elif kind == "force":
            obj = objects_fem.makeConstraintForce(doc, "Force")
            _add(obj, "String", AXIS, "normal")
            _add(obj, "Bool", FLIP, False)
        elif kind == "pressure":
            obj = objects_fem.makeConstraintPressure(doc, "Pressure")
        elif kind == "temperature":
            obj = objects_fem.makeConstraintTemperature(doc, "Temperature")
        elif kind not in ("heat", "convection"):
            obj = _setup().make(target, kind, names, doc, objects_fem)
        else:
            obj = objects_fem.makeConstraintHeatflux(doc, "Heat")
            obj.ConstraintType = "Convection" if kind == "convection" else "DFlux"
            obj.AmbientTemp = f"{ROOM + 273.15} K"
        number_of = len(conditions(target, kind))
        obj.Label = tr(TABLE[kind][0]) + (
            f" {number_of + 1}" if kind != "fixed" and (number_of or kind in _numbered) else "")
        _refer(target, obj, names)
        target.addObject(obj)
        if kind in ("force", "bearing"):
            obj.DirectionVector = direction(target, obj)
        if kind in START:
            _put(target, obj, START[kind] if number is None else number)
        elif kind != "fixed":
            _setup().mirror(target, obj)
        return obj

    obj = _undoable(doc, tr(TABLE[kind][0]), make)
    show_directions(target)
    return obj


def _take_faces(target, obj, names):
    left = [n for n in faces(obj) if n not in names]
    if len(left) == len(faces(obj)):
        return
    if left:
        _refer(target, obj, left)
        if kind_of(obj) == "heat":
            _put(target, obj, value(obj))
    else:
        obj.Document.removeObject(obj.Name)


def delete(target, obj):
    _undoable(target.Document, tr("Delete"), lambda: obj.Document.removeObject(obj.Name))


def missing(target):
    """What the study still needs before it can be calculated: a list of texts."""
    out, kind = [], study_kind(target)
    if kind == "flow":
        return _flow().missing(target)
    if kind == "motion":
        out = _motion().missing(target)
        if out:
            return out
    if is_assembly(part(target)):
        if not members(target):
            return [tr("The assembly has no parts to be seen.")]
    elif not _solid(part(target)):
        return [tr("The part has no solid body.")]
    given = [k for _o, k in active(target)]
    if kind not in ("heat", "motion") and not set(given) & set(SUPPORTS):
        out.append(tr("Fix at least one face."))
    moved = any(k == "shift" and any(_setup().data(o)[a] for a in "xyz")
                for o, k in active(target))
    pressed = kind == "static" and is_assembly(part(target)) and any(
        float(text.split("|")[4]) for text in option(target, RULES))
    if kind in ("static", "dynamic", "buckling") and not set(given) & set(MECHANICAL) and not (
            kind == "static" and (moved or pressed)):
        out.append(tr("Add a force or a pressure."))
    if kind == "heat":
        if not set(given) & set(THERMAL):
            out.append(tr("Add a temperature or a heating power."))
        elif set(given) & {"heat", "source"} and not option(target, WARMING) and not (
                set(given) & {"temperature", "convection", "radiation"}):
            out.append(tr("The heat has to go somewhere: add a temperature, or air or liquid."))
    for obj, sort in active(target):
        if sort not in _setup().WHOLE[:2] and not _has_faces(target, obj):
            out.append(tr("“{}” has lost its face. Set it again.").format(obj.Label))
    needed = ["young", "strength"] if kind != "motion" else []
    if kind in ("frequency", "dynamic", "motion") or set(given) & {"weight", "spin"}:
        needed.append("density")
    if kind == "heat":
        needed += ["conductivity", "expansion", "density", "capacity"]
    for item, _shape_ in members(target):
        data = material(target, item)
        if not data or any(data[name] <= 0 for name in needed):
            out.append(tr("Choose a material."))
            break
    return out


def _has_faces(target, obj):
    count = {o.Name: len(s.Faces) for o, s in members(target)}
    for name in faces(obj):
        *item, face = name.split(".")
        if int(face[4:]) > (count.get(item[0], 0) if item else max(count.values())):
            return False
    return bool(faces(obj))


# --- the bar beside the pointer (see relationbar.py) ----------------------------------------

def selected(target):
    """The selected faces of the study's part; None if anything else is selected."""
    names = []
    for item in Gui.Selection.getSelectionEx("", 0):
        for sub in item.SubElementNames or ("",):
            face = locate(part(target), item.Object, sub)
            if not face:
                return None
            if face not in names:
                names.append(face)
    return names


def applicable(target, names):
    held = {n for o, _k in conditions(target, "fixed") for n in faces(o)}
    kind = study_kind(target)
    if kind == "flow":
        return _flow().applicable(target, names)
    flat = not _setup().is_round(target, names)
    offered = ((("fixed",) + (("slide",) if flat else ("round",))) if kind != "motion" else ()) + {
        "motion": ("force",), "frequency": (), "heat": THERMAL[:3]}.get(kind, (
            "force", "pressure") + (() if flat else ("torque", "bearing")))
    if kind == "static" and not is_assembly(part(target)):
        offered += ("keep",)
    return [k for k in offered if not (k == "fixed" and set(names) <= held)
            and not (k == "keep" and set(names) <= set(kept_faces(target)))]


def existing(target, names):
    """(name, kind) of what acts on one of the faces."""
    out = [(o.Name, k) for o, k in active(target) if set(faces(o)) & set(names)]
    if study_kind(target) == "flow":
        return _flow().existing(target, names)
    if set(kept_faces(target)) & set(names):
        out.append((KEEP, "keep"))
    return out


def describe(target, name):
    """The value to show beside an entry of the bar."""
    obj = target.Document.getObject(name)
    kind = kind_of(obj) if obj else None
    return text(value(obj), UNITS[kind]).strip() if kind in EDITABLE else ""


def text(number, unit):
    digits = 0 if abs(number) >= 1000 else 1 if abs(number) >= 100 else 2 if abs(number) >= 1 else 4
    shown = QtCore.QLocale().toString(float(number), "f", digits)
    point = QtCore.QLocale().decimalPoint()
    if point in shown:
        shown = shown.rstrip("0").rstrip(point)
    return f"{shown} {unit}"


def fixed(number, digits):
    """With so many places behind the decimal sign of this computer."""
    return QtCore.QLocale().toString(float(number), "f", digits)


def no_arrows(field):
    """A number field without the small arrows. With a style sheet, as FreeCAD has one, Qt 6.12
    leaves no room for the number itself then, so there they are only made invisible."""
    if QtWidgets.QApplication.instance().styleSheet():
        field.setStyleSheet(", ".join(f"QAbstractSpinBox::{part}" for part in (
            "up-button", "down-button", "up-arrow", "down-arrow"))
            + " { width: 0px; height: 0px; border: none; image: none; }")
    else:
        field.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)


def _ask(kind, start):
    unit = UNITS[kind]
    number, ok = QtWidgets.QInputDialog.getDouble(
        Gui.getMainWindow(), tr(TABLE[kind][0]), f"{tr(TABLE[kind][0])} ({unit})", start,
        -1e9, 1e9, 3)
    return number if ok and (number or kind == "temperature") else None


def apply(target, kind, names, number=None):
    if kind in ("inlet", "outlet"):
        return _flow().open_faces(target, kind, names)
    if kind in EDITABLE:
        number = _ask(kind, START[kind]) if number is None else number
        if number is None:
            return ""
    turned = kind == "force" and number < 0
    try:
        obj = add(target, kind, names, -number if turned else number)
    except ValueError as error:  # the face does not suit
        return str(error)
    if turned:
        set_value(target, obj, number)
    return ""


def remove(target, name):
    if name in (INLET, OUTLET):
        return _flow().close_faces(target, name, selected(target) or [])
    if name == KEEP:
        names = selected(target) or []
        left = [n for n in kept_faces(target) if n not in names]
        _undoable(target.Document, tr("Delete"),
                  lambda: setattr(target, KEEP, [(part(target), n) for n in left]))
    else:
        delete(target, target.Document.getObject(name))


def edit(target, name, number=None):
    obj = target.Document.getObject(name)
    if number is None:
        number = _ask(kind_of(obj), value(obj))
    if number is not None:
        set_value(target, obj, number)
    return ""


# --- calculation ------------------------------------------------------------------------

_facts = {}  # what a shape is recognized by; measuring it takes time


def _shape_facts(shape):
    key = (shape.hashCode(), len(shape.Faces), str(shape.Placement))
    if key not in _facts:
        if len(_facts) > 500:
            _facts.clear()
        # the box of a shape changes a little once it has been drawn; that of a copy does not
        box = shape.copy(False, False).BoundBox
        _facts[key] = [len(shape.Faces), len(shape.Edges), round(shape.Volume, 4),
                       round(shape.Area, 4), *(round(x, 4) for x in (
                           box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax))]
    return _facts[key]


def _hash(parts):
    return hashlib.sha1(repr(parts).encode()).hexdigest()


def _geometry_mark(target):
    return _hash([(o.Name, _shape_facts(s)) for o, s in members(target)]
                 + [str(part(target).Placement)])


def signature(target, kind=None):
    """Changes with everything that changes the result of this kind of study."""
    kind = kind or study_kind(target)
    if kind == "net":
        return _hash([_geometry_mark(target), getattr(target, FINE), *_setup().mesh_mark(target)])
    whole_, parts = is_assembly(part(target)), []
    for item, shape in members(target):
        data = material(target, item) or {}
        parts += ([item.Name] if whole_ else []) + _shape_facts(shape)
        if kind not in ("motion", "flow"):
            parts += [data.get("young"), data.get("poisson")]
        if kind in ("frequency", "dynamic", "motion") or kind in ("static", "buckling", "heat") and (
                conditions(target, "weight") or conditions(target, "spin")):
            parts.append(data.get("density"))
        if kind == "heat":
            parts += [data.get(k) for k in ("conductivity", "expansion")]
            if option(target, WARMING):
                parts += [data.get(k) for k in ("density", "capacity")]
    if kind != "static":
        parts.append(kind)
    if kind in ("static", "dynamic") and option(target, LARGE):
        parts.append("large")
    if kind in ("static", "frequency", "buckling", "dynamic") and whole_:
        rules = [[pair, gap, _setup().rule(target, pair)] for pair, gap in _setup().near(target)]
        if any(gap or how["kind"] != "bonded" for _p, gap, how in rules):
            parts += ["contact", rules]
    if kind not in ("motion", "flow"):
        parts += _setup().mesh_mark(target)
    if kind == "static" and option(target, BENT):
        parts.append("bent")
        parts += [_curve(material(target, o)) for o, _s in members(target) if material(target, o)]
    if kind == "dynamic":
        curve = option(target, CURVE)
        parts += [curve, option(target, DAMPING), option(target, DURATION),
                  option(target, HERTZ) if curve == "sine" else
                  option(target, LENGTH) if curve != "step" else 0]
    if kind == "motion":
        parts += _motion().signature(target)
    if kind == "flow":
        parts += _flow().signature(target)
    if kind == "heat" and option(target, WARMING):
        parts.append(option(target, WARM_TIME))
    for obj, name in conditions(target):
        if name not in LOADS[kind] and (name not in SUPPORTS or kind in ("motion", "flow")):
            continue
        parts += [name, sorted(faces(obj))]
        if name != "fixed":
            parts.append(round(value(obj), 6))
        if name in _setup().FIELDS:
            parts.append(sorted(_setup().data(obj).items()))
        if name == "torque":
            parts.append(getattr(obj, FLIP, False))
        if name in ("force", "bearing"):
            parts += [round(x, 5) for x in direction(target, obj)]
        if name == "convection":
            parts.append(ambient(obj))
    return _hash(parts)


def element_size(shape, factor, only_limit=False):
    """From the mean wall thickness, but bounded for very thick and very thin parts.

    With only_limit, the smallest size that a desktop computer still solves quickly.
    """
    length = shape.BoundBox.DiagonalLength
    size = min(max(2 * shape.Volume / shape.Area * .8, length / 60), length / 12) * factor
    # About 8 elements per cube of that size; keep to what a desktop computer solves quickly.
    limit = (8 * shape.Volume / 250000) ** (1 / 3)
    return limit if only_limit else max(size, limit)


def _solver_material(data):
    """In mm, N, MPa, t, s and K."""
    return {"young": data["young"], "poisson": data["poisson"], "strength": data["strength"],
            "density": data["density"] * 1e-12, "conductivity": data["conductivity"],
            "expansion": data["expansion"] * 1e-6, "capacity": data["capacity"] * 1e6}


def job(target, folder, optimize, net=False):
    """Writes the files for solver/simsolver.py. Returns the member's name for each solid."""
    import numpy as np

    kind = "net" if net else "static" if optimize else study_kind(target)
    if kind == "motion":
        return _motion().job(target, folder)
    if kind == "flow":
        return _flow().job(target, folder)
    factor, cells, steps = FINENESS[getattr(target, FINE)]
    items = members(target)
    if is_assembly(part(target)):
        shape, owner = join(target)

        def ids(names):
            return _joined_faces(target, shape, names)
    else:
        shape, owner = part(target).Shape.copy(), [0]

        def ids(names):
            return [int(n[4:]) for n in names]

    loads, more = [], {"temperatures": [], "heat": [], "convection": [], "radiation": [],
                       "sources": [], "supports": []}
    for obj, name in () if net else active(target):
        if name == "force":
            way = direction(target, obj) * value(obj)
            loads.append({"type": name, "faces": ids(faces(obj)), "vector": list(way)})
        elif name == "pressure":
            loads.append({"type": name, "faces": ids(faces(obj)), "value": value(obj)})
        elif name == "convection":
            more[name].append({"faces": ids(faces(obj)), "film": value(obj),
                               "ambient": ambient(obj)})
        elif name not in ("fixed", "temperature", "heat"):
            place, entry = _setup().for_job(target, obj, name, ids)
            if place == "sources":
                owners = {n.split(".")[0] for n in entry.pop("names") if "." in n}
                entry["solids"] = [i for i, k in enumerate(owner)
                                   if not owners or items[k][0].Name in owners]
            (loads if place == "loads" else more[place]).append(entry)
        elif name != "fixed":
            more["temperatures" if name == "temperature" else name].append(
                {"faces": ids(faces(obj)), "value": value(obj)})
    fixed = sorted({i for o, _k in active(target, "fixed") for i in ids(faces(o))})
    own = option(target, SIZE)
    sizes = [min(own, s.BoundBox.DiagonalLength / 3) if own > 0 else element_size(s, factor)
             for s in shape.Solids]
    limit = element_size(shape, factor, True) * (.5 if own > 0 else 1)
    out = {"fixed": fixed, "loads": loads, "sizes": [max(s, limit) for s in sizes],
           "materials": [_solver_material(material(target, items[k][0])) for k in owner],
           "size": max(*sizes, limit), "least": max(min(sizes) / 12, limit / 4),
           "mesh": _setup().mesh_job(target, ids), "supports": more.pop("supports"), "gmsh": program("gmsh"), "ccx": program("ccx"),
           "keep": [fixed] + [x["faces"] for x in loads if "faces" in x] + (
               [ids(kept_faces(target))] if kept_faces(target) else [])}
    out["poisson"] = out["materials"][0]["poisson"]
    large = option(target, LARGE) and kind in ("static", "dynamic") and not optimize
    steps_ = False
    if is_assembly(part(target)) and kind in ("static", "frequency", "buckling", "dynamic"):
        out.update(_setup().touch_job(target, owner))
        steps_ = kind == "static" and _setup().stepwise(target)
    bent = kind == "static" and option(target, BENT) and not optimize
    out["study"] = kind
    if kind == "static" and not optimize and (large or bent or steps_):
        out.update(study="gradual", large=large)
        for data, k in zip(out["materials"], owner):
            if bent:
                data["curve"] = _curve(material(target, items[k][0]))
    elif kind == "static" and not optimize and option(target, REFINE):
        out["refine"] = {"rounds": 5, "most": 150000}
    if kind in ("frequency", "buckling"):
        out["modes"] = MODES
    elif kind == "dynamic":
        out.update(large=large, curve=option(target, CURVE), length=option(target, LENGTH) / 1000,
                   hertz=option(target, HERTZ), damping=option(target, DAMPING),
                   duration=option(target, DURATION) / 1000)
    elif kind == "heat":
        out.update(more, start=ROOM,
                   duration=option(target, WARM_TIME) if option(target, WARMING) else 0)
    if optimize:
        out["optimize"] = {"share": getattr(target, SHARE), "cells": cells, "steps": steps,
                           "layers": 2, "radius": 2.2}
        exact = min(.05, shape.BoundBox.DiagonalLength / 4000)
        shape.tessellate(exact)
        points, triangles, face = [], [], []
        for i, one in enumerate(shape.Faces, 1):
            own, corners = one.tessellate(exact)
            triangles += [[k + len(points) for k in t] for t in corners]
            face += [i] * len(corners)
            points += [tuple(p) for p in own]
        np.savez(os.path.join(folder, "body.npz"), vertices=np.array(points, float),
                 triangles=np.array(triangles, int), face=np.array(face, int))
    solid = shape.Solids[0] if len(shape.Solids) == 1 else shape
    solid.exportBrep(os.path.join(folder, "part.brep"))
    with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as file:
        json.dump(out, file)
    return [items[k][0].Name for k in owner]


def program(name):
    """Path of Gmsh or CalculiX: from FreeCAD's preferences, else beside FreeCAD."""
    group, key = {"gmsh": ("Gmsh", "gmshBinaryPath"), "ccx": ("Ccx", "ccxBinaryPath")}[name]
    chosen = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/" + group).GetString(key)
    for place in (chosen, os.path.join(App.getHomePath(), "bin", name), name):
        found = shutil.which(place) if place else None
        if found:
            return found
    return ""


ERRORS = {
    "mesh": N("No mesh could be made. Does the part have tiny edges or faces, or gaps?"),
    "solve": N("The solver found no solution. Try a finer or coarser setting."),
    "load": N("A load has no effect on the part."),
    "fixed": N("Fix at least one face."),
    "loose": N("“{}” is not connected to anything that is held. Do the parts touch?"),
    "slides": N("“{}” slides away or lifts off, because nothing but contact holds it. Fix it, "
                "press it on, or join it firmly to its neighbor."),
    "moves": N("“{}” can still {}. Hold it in this direction as well, or join it to another part."),
    "buckle": N("No buckling was found for this load. Does it press the part together?"),
    "cold": N("“{}” has no way to give off heat. Add a temperature, or air or liquid."),
    "gives": N("At {} % of the way no balance was found: the part gives way there, or the "
               "deformation is too large for this mesh."),
    "rigid": N("Nothing can move: the mates hold every part."),
    "blocked": N("The movement is blocked after {} s: the mates do not let the parts go on. "
                 "Is there a second motor, or a dead center?"),
    "jammed": N("After {} s “{}” is pressed against “{}” and cannot get out of the way. Use a "
                "motor with a torque or force instead of a speed, or a shorter duration."),
    "flow": N("The calculation of the flow did not settle. Try a finer or coarser setting."),
    "closed": N("Nothing gets from the inlet to the outlet, or the way is narrower than the boxes "
                "of the calculation. Try “Fine”."),
    "vtk": N("VTK was not found, which FreeCAD usually brings along. Switch off “Collisions”."),
}
PHASES = {"mesh": N("Making the mesh"), "solve": N("Calculating"),
          "optimize": N("Finding the best shape"), "shape": N("Smoothing the shape"),
          "check": N("Checking the new shape"), "flow": N("Following the flow")}
_SHARES = {"mesh": (0, .08), "solve": (.08, 1.), "optimize": (.12, .72), "shape": (.72, .8),
           "check": (.8, 1.), "flow": (.02, 1.)}


class Runner(QtCore.QObject):
    """Runs one calculation at a time without blocking FreeCAD."""

    progress = QtCore.Signal(str, float)
    finished = QtCore.Signal(str)  # empty, or what went wrong

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._folder = None
        self.message = ""

    def running(self):
        return self._process is not None

    def start(self, target, optimize=False, net=False):
        """Returns what is missing, or an empty text. net: only the mesh."""
        from freecad.utils import get_python_exe

        if self.running():
            return ""
        lacking = missing(target) if not net else []
        if lacking:
            return lacking[0]
        python = get_python_exe()
        for name, path in (("Gmsh", program("gmsh")), ("CalculiX", program("ccx")),
                           ("Python", python)):
            if not path and (name == "Python" or study_kind(target) not in ("motion", "flow")):
                return tr("{} was not found. FreeCAD usually brings it along.").format(name)
        if study_kind(target) not in ("motion", "flow"):
            settle(target)
        self._target, self._optimize = target, optimize
        self._kind = "net" if net else "part" if optimize else result_kind(target)
        self._signature = signature(target, _study_of(self._kind))
        self._folder = tempfile.mkdtemp(prefix="featureflow_")
        try:
            self._names = job(target, self._folder, optimize, net)
        except Exception as error:
            self._clean()
            return str(error)
        self._error = self._unchecked = ""
        self._phase, self._rest, self._share, self._detail = "mesh", b"", 0., ""
        self._process = process = QtCore.QProcess(self)
        process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        process.readyRead.connect(self._read)
        process.finished.connect(self._done)
        process.errorOccurred.connect(self._failed)
        script = os.path.join(os.path.dirname(__file__), "solver", "simsolver.py")
        process.start(python, ["-B", script, self._folder])
        self.progress.emit(tr(PHASES["mesh"]), 0.)
        return ""

    def cancel(self):
        if self.running():
            self._error = "cancel"
            self._process.closeWriteChannel()  # the program then stops its helpers

    def shut_down(self):
        """At the end of the session; does not wait for signals."""
        if self.running():
            process, self._process = self._process, None
            process.blockSignals(True)
            process.closeWriteChannel()
            if not process.waitForFinished(1500):
                process.kill()
                process.waitForFinished(500)
            self._clean()

    def _read(self):
        data = self._rest + bytes(self._process.readAll())
        *lines, self._rest = data.split(b"\n")
        for line in lines:
            words = line.decode(errors="replace").split()
            if not words:
                continue
            if words[0] == "PHASE":
                self._phase = words[1]
                self._report(0)
            elif words[0] == "STEP":
                self._report(int(words[1]) / int(words[2]))
            elif words[0] == "ROUND":
                self._report(0)
                self.progress.emit(tr("Round {} with a finer mesh").format(words[1])
                                   if words[1] != "1" else tr(PHASES["solve"]), self._share)
            elif words[0] == "ERROR":
                self._error, self._detail = words[1], (words[2:] or [""])[0]
            elif words[0] == "UNCHECKED":
                self._unchecked = words[1]
            elif words[0] != "DONE":
                App.Console.PrintLog("FeatureFlow: " + " ".join(words) + "\n")
                self.message = " ".join(words)

    def _report(self, part_done):
        first, last = _SHARES[self._phase]
        if self._optimize and self._phase == "solve":
            last = .12
        self._share = max(self._share, first + (last - first) * min(part_done, 1))
        self.progress.emit(tr(PHASES[self._phase]), self._share)

    def _failed(self, error):
        if error == QtCore.QProcess.FailedToStart:
            self._done(1)

    def _done(self, code, *_status):
        if self._process is None:
            return
        self._read()
        self._process.deleteLater()
        self._process = None
        message = ""
        if self._error == "cancel":
            message = tr("Cancelled.")
        elif self._error or code:
            message = self._explain() or tr("The calculation stopped: {}").format(
                self.message or code)
        else:
            try:
                store(self._target, self._folder, self._signature, self._optimize, self._kind,
                      self._names)
                if self._unchecked:
                    message = tr("The new shape is there, but it could not be checked.")
            except Exception as error:
                message = tr("The calculation stopped: {}").format(error)
        self._clean()
        self.finished.emit(message)

    def _explain(self):
        if self._error not in ERRORS:
            return ""
        detail = self._detail
        if self._error in ("loose", "cold", "slides") and detail.isdigit():
            obj = self._target.Document.getObject(self._names[min(int(detail), len(self._names) - 1)])
            detail = obj.Label if obj else ""
        if self._error == "moves":
            number, way, axis = detail.split("|")
            obj = self._target.Document.getObject(self._names[int(number)])
            return tr(ERRORS["moves"]).format(obj.Label if obj else "?", (
                tr("turn around {}") if way == "turn" else tr("move along {}")).format(axis.upper()))
        if self._error == "jammed":
            moment, *parts = detail.split("|")
            parts = [self._target.Document.getObject(self._names[int(k)]) for k in parts]
            return tr(ERRORS["jammed"]).format(moment, *(o.Label if o else "?" for o in parts))
        return tr(ERRORS[self._error]).format(detail)

    def _clean(self):
        if self._folder:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None


# --- results ----------------------------------------------------------------------------

def result(target, kind="part"):
    return next((o for o in target.Group if getattr(o, KIND, "") == kind), None)


def shape_mesh(target):
    """The optimized shape as a mesh object."""
    return result(target, "mesh")


def _study_of(kind):
    """The kind of study that makes this kind of result."""
    return kind if kind in STUDIES or kind == "net" else "static"


def outdated(target, obj):
    return obj.Signature != signature(target, _study_of(getattr(obj, KIND)))


def store(target, folder, mark, optimize, kind="part", names=()):
    doc = target.Document
    import Mesh
    import numpy as np

    def make():
        obj = _store_result(target, kind, os.path.join(folder, "part_result.npz"), mark,
                            sum(s.Volume for _o, s in members(target)))
        obj.Members = list(names) if is_assembly(part(target)) else []
        if not optimize:
            return
        old = result(target, "shape")
        if old is not None:
            doc.removeObject(old.Name)
        data = np.load(os.path.join(folder, "shape.npz"))
        mesh = Mesh.Mesh(data["points"][data["triangles"]].tolist())
        obj = shape_mesh(target)
        if obj is None:
            obj = doc.addObject("Mesh::Feature", "OptimizedShape")
            _add(obj, "String", KIND, "mesh")
            _add(obj, "String", "Signature")
            _add(obj, "Float", "Share")
            target.addObject(obj)
        obj.Label = tr("Optimized Shape")
        obj.Mesh = mesh
        obj.Signature = mark
        obj.Share = float(data["share"])
        if obj.ViewObject:
            obj.ViewObject.ShapeAppearance = (App.Material(DiffuseColor=(.55, .68, .82)),)
            obj.ViewObject.Visibility = False
        checked = os.path.join(folder, "shape_result.npz")
        if os.path.exists(checked):
            _store_result(target, "shape", checked, mark, mesh.Volume)

    _undoable(doc, tr("Calculate"), make)


def _store_result(target, kind, path, mark, volume):
    import numpy as np

    doc = target.Document
    obj = result(target, kind)
    if obj is None:
        obj = doc.addObject("App::FeaturePython", "Result")
        _add(obj, "String", KIND, kind)
        _add(obj, "FileIncluded", "Data")
        _add(obj, "String", "Signature")
        for name in ("MaxStress", "MaxMove", "Volume"):
            _add(obj, "Float", name)
        _add(obj, "Bool", "MaxAtSupport")
        _add(obj, "Integer", "Elements")
        target.addObject(obj)
        obj.Label = (tr("Result") if kind == "part" else tr("Result of the Optimized Shape")
                     if kind == "shape" else tr("Mesh") if kind == "net" else f"{tr('Result')} ({tr(STUDIES[kind])})")
        if obj.ViewObject:
            obj.ViewObject.Proxy = 0
    for sort, name in (("Float", "MaxTemperature"), ("Float", "MinTemperature"),
                       ("Float", "MaxSpeed"), ("Float", "MaxPlastic"), ("Float", "MaxStays"),
                       ("FloatList", "Frequencies"), ("FloatList", "Factors"), ("FloatList", "PartStress"),
                       ("Float", "Drag"), ("Float", "DragCoefficient"), ("Float", "FrontArea"),
                       ("Float", "PressureLoss"), ("Float", "Reynolds"), ("Vector", "FlowForce"),
                       ("StringList", "Members")):  # not in results of version 0.10
        _add(obj, sort, name)
    with np.load(path) as data:
        obj.MaxStress = obj.MaxMove = 0.
        if "mises" in data:
            obj.MaxStress = float(data["mises"].max())
            obj.MaxAtSupport = bool(data["fixed"][data["mises"].argmax()])
            solid = data["solid"]
            obj.PartStress = [float(data["mises"][solid == i].max()) if (solid == i).any() else 0.
                              for i in range(int(solid.max()) + 1)]
        obj.MaxPlastic = float(data["plastic"].max()) if "plastic" in data else 0.
        obj.MaxStays = (float(np.linalg.norm(data["stays"], axis=1).max())
                        if "stays" in data else 0.)
        if "move" in data:
            obj.MaxMove = float(np.linalg.norm(data["move"], axis=1).max())
        if "temperature" in data:
            hot, cold = data["temperature"], data["temperature"]
            if "history_hot" in data:
                hot, cold = data["history_hot"], data["history_cold"]
            obj.MaxTemperature, obj.MinTemperature = float(hot.max()), float(cold.min())
        obj.Frequencies = [float(f) for f in data["frequencies"]] if "frequencies" in data else []
        obj.Factors = [float(f) for f in data["factors"]] if "factors" in data else []
        obj.Elements = int(data["cells"])
        if "history_speed" in data:
            obj.MaxSpeed = float(data["history_speed"].max())
        if "paths" in data:
            obj.MaxSpeed, obj.Reynolds = float(data["top"]), float(data["reynolds"])
        if "drag" in data:
            obj.DragCoefficient, obj.FrontArea = float(data["drag"]), float(data["area"])
            obj.FlowForce = V(*map(float, data["force"]))
            obj.Drag = obj.FlowForce.dot(_flow().WAYS[option(target, TOWARDS)][1])
        obj.PressureLoss = float(data["loss"]) if "loss" in data else 0.
    obj.Data = path
    obj.Volume = volume
    obj.Signature = mark
    return obj


def load(obj):
    """The arrays of a result."""
    import numpy as np

    with np.load(obj.Data) as data:
        return {name: data[name] for name in data.files}


def strengths(target, obj):
    """Yield strength for each solid of a result."""
    names = getattr(obj, "Members", None) or [None]
    items = {o.Name: o for o, _s in members(target)}
    return [(material(target, items.get(n)) or {"strength": 0.})["strength"] for n in names]


def safety(target, obj):
    if not obj.MaxStress:
        return float("inf")
    limits = strengths(target, obj)
    if len(limits) < 2:
        return limits[0] / obj.MaxStress
    return min((limit / most for limit, most in zip(limits, obj.PartStress) if most > 0),
               default=float("inf"))


def mass(target, volume):
    """Kilograms for a volume in mm3."""
    return volume * 1e-9 * (material(target) or {}).get("density", 0)


def make_solid(target):
    """The optimized shape as a body that other features and assemblies can use."""
    import Part

    doc, source = target.Document, shape_mesh(target)

    def make():
        mesh = source.Mesh.copy()
        if mesh.CountFacets > 12000:
            mesh.decimate(12000)
        shape = Part.Shape()
        shape.makeShapeFromMesh(mesh.Topology, .01)
        shape = Part.makeSolid(shape)
        if shape.Volume < 0:
            shape.reverse()
        obj = doc.addObject("Part::Feature", "LightPart")
        obj.Shape = shape.removeSplitter()
        obj.Label = tr("{} (optimized)").format(part(target).Label)
        return obj

    return _undoable(doc, tr("Use as Body"), make)
