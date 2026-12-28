# SPDX-License-Identifier: LGPL-2.1-or-later
"""What Claude can do in FreeCAD. The descriptions are in resources/claude/tools.json.

Each change is one undo step, and nothing of it stays if it fails.
"""
import base64
import contextlib
import io
import json
import math
import os
import tempfile
import traceback

import FreeCAD as App
import FreeCADGui as Gui
import Part
import Sketcher

from . import mates, relations, workflow
from .catalog import command

V = App.Vector
python_allowed = False  # switched on by the user, until FreeCAD closes
MANY = 150  # entries in one list


class Problem(Exception):
    """An explanation for Claude, not a fault of the addon."""


# --- finding and describing ---------------------------------------------------
def _doc():
    if App.ActiveDocument is None:
        raise Problem("No document is open. Use new_document first.")
    return App.ActiveDocument


def _object(name):
    doc = _doc()
    obj = doc.getObject(str(name))
    if obj is None:
        same = doc.getObjectsByLabel(str(name))
        if len(same) != 1:
            raise Problem(f"There is no object {name!r}." if not same else
                          f"Several objects are labelled {name!r}. Use the name instead.")
        obj = same[0]
    return obj


def _numbers(vector):
    return [round(x, 4) + 0.0 for x in vector]


def _value(value):
    if isinstance(value, (bool, int, str)) or value is None:
        return value
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, App.Units.Quantity):
        return str(value.UserString)
    if isinstance(value, V):
        return _numbers(value)
    if isinstance(value, App.Placement):
        return {"position": _numbers(value.Base), "axis": _numbers(value.Rotation.Axis),
                "angle": round(math.degrees(value.Rotation.Angle), 4)}
    if hasattr(value, "Name") and hasattr(value, "TypeId"):
        return value.Name
    if isinstance(value, (list, tuple)):
        return [_value(v) for v in value[:MANY]]
    return str(value)[:200]


def _line(obj):
    entry = {"name": obj.Name, "type": obj.TypeId}
    if obj.Label != obj.Name:
        entry["label"] = obj.Label
    if obj.ViewObject and not obj.ViewObject.Visibility:
        entry["hidden"] = True
    if not obj.isValid():
        entry["error"] = obj.getStatusString()
    return entry


def _children(obj):
    return [o for o in getattr(obj, "Group", []) if o is not None]


def _tree(obj, seen):
    seen.add(obj.Name)
    entry = _line(obj)
    inside = [_tree(o, seen) for o in _children(obj) if o.Name not in seen
              and not o.isDerivedFrom("App::Origin")]
    if inside:
        entry["contains"] = inside
    return entry


def _surface(face):
    surface = face.Surface
    entry = {"kind": type(surface).__name__.lower(), "center": _numbers(face.CenterOfMass),
             "area": round(face.Area, 3)}
    if isinstance(surface, Part.Plane):
        entry["normal"] = _numbers(face.normalAt(*face.Surface.parameter(face.CenterOfMass)))
    if hasattr(surface, "Radius"):
        entry["radius"] = round(surface.Radius, 4)
    if hasattr(surface, "Axis") and not isinstance(surface, Part.Plane):
        entry["axis"] = _numbers(surface.Axis)
    return entry


def _curve(edge):
    curve = edge.Curve
    entry = {"kind": type(curve).__name__.lower(), "length": round(edge.Length, 4)}
    if hasattr(curve, "Radius"):
        entry["radius"] = round(curve.Radius, 4)
        entry["center"] = _numbers(curve.Center)
    if len(edge.Vertexes) == 2:
        entry["from"], entry["to"] = (_numbers(v.Point) for v in edge.Vertexes)
    return entry


def get_model():
    if App.ActiveDocument is None:
        return {"document": None, "open_documents": []}
    doc, seen = App.ActiveDocument, set()
    children = {c.Name for o in doc.Objects for c in _children(o)}
    roots = [o for o in doc.Objects if o.Name not in children
             and not o.isDerivedFrom("App::Origin") and not o.isDerivedFrom("App::OriginFeature")]
    editing = Gui.ActiveDocument.getInEdit() if Gui.ActiveDocument else None
    edited = mates.active_assembly() or getattr(editing, "Object", None)
    chosen = [{"object": s.Object.Name, "elements": list(s.SubElementNames)}
              for s in Gui.Selection.getSelectionEx()]
    return {"document": doc.Label, "saved_as_file": bool(doc.FileName), "units": "mm, degrees",
            "objects": [_tree(o, seen) for o in roots], "selected_by_user": chosen,
            "user_is_editing": getattr(edited, "Name", bool(editing)),
            "open_documents": [d.Label for d in App.listDocuments().values()]}


def inspect_object(name, elements=True):
    obj = _object(name)
    result = _line(obj)
    result["properties"] = {
        p: _value(getattr(obj, p)) for p in obj.PropertiesList
        if "Hidden" not in obj.getEditorMode(p) and p not in ("Shape", "Label", "Group", "Geometry",
                                                               "Constraints", "ExternalGeo")
        and not p.startswith("_") and not any(k in obj.getTypeIdOfProperty(p)
                                               for k in ("PythonObject", "PartShape", "Material"))}
    if workflow.is_sketch(obj):
        result["sketch"] = _describe_sketch(obj)
        return result
    shape = getattr(obj, "Shape", None)
    if shape is not None and not shape.isNull():
        box = shape.BoundBox
        result["size"] = {"min": _numbers((box.XMin, box.YMin, box.ZMin)),
                          "max": _numbers((box.XMax, box.YMax, box.ZMax)),
                          "volume": round(shape.Volume, 3)}
        if elements:
            result["faces"] = {f"Face{i}": _surface(f)
                               for i, f in enumerate(shape.Faces[:MANY], 1)}
            result["edges"] = {f"Edge{i}": _curve(e)
                               for i, e in enumerate(shape.Edges[:MANY], 1)}
            left = max(0, len(shape.Faces) - MANY) + max(0, len(shape.Edges) - MANY)
            if left:
                result["not_listed"] = left
    return result


VIEWS = {"isometric": "viewIsometric", "front": "viewFront", "back": "viewRear",
         "left": "viewLeft", "right": "viewRight", "top": "viewTop", "bottom": "viewBottom"}


def take_picture(view="current"):
    _doc()
    shown = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
    if not hasattr(shown, "saveImage"):
        raise Problem("No 3D view is in front in FreeCAD.")
    if view != "current" and view not in VIEWS:
        raise Problem("Unknown view. Use current or one of " + ", ".join(VIEWS))
    camera = shown.getCamera()
    moving = shown.isAnimationEnabled()
    folder = tempfile.mkdtemp(prefix="featureflow")
    path = os.path.join(folder, "view.png")
    try:
        if view != "current":
            shown.setAnimationEnabled(False)
            getattr(shown, VIEWS[view])()
            shown.fitAll()
        width, height = shown.getSize()
        scale = min(1.0, 1200 / max(width, height, 1))
        shown.saveImage(path, max(1, int(width * scale)), max(1, int(height * scale)), "Current")
        with open(path, "rb") as file:
            data = base64.b64encode(file.read()).decode()
    finally:
        if view != "current":  # the user's own view stays as it was
            shown.setCamera(camera)
            shown.setAnimationEnabled(moving)
        if os.path.exists(path):
            os.remove(path)
        os.rmdir(folder)
    return {"content": [{"type": "image", "data": data, "mimeType": "image/png"}]}


# --- changing -----------------------------------------------------------------
@contextlib.contextmanager
def _step(title):
    """One undo step that leaves nothing behind when it fails."""
    editing = Gui.ActiveDocument.getInEdit() if Gui.ActiveDocument else None
    if Gui.Control.activeDialog() or (editing and not editing.TypeId.startswith("AssemblyGui::")):
        raise Problem("The user is editing something in FreeCAD. Ask them to finish that first.")
    doc = _doc()
    doc.openTransaction("Claude: " + title)
    try:
        yield doc
        doc.recompute()
    except BaseException:
        doc.abortTransaction()
        doc.recompute()
        raise
    doc.commitTransaction()


def _checked(obj):
    """Recompute, and fail with FreeCAD's own reason if the object is broken."""
    obj.Document.recompute()
    if not obj.isValid():
        raise Problem(f"FreeCAD cannot build this: {obj.getStatusString()}")
    return obj


def _show(obj, first=False):
    """Let the user see the result, without moving a view that already shows it."""
    view = Gui.ActiveDocument.ActiveView
    if not hasattr(view, "getPointOnViewport"):
        return
    if first:
        view.viewIsometric()
    box = obj.Shape.BoundBox
    if not box.isValid():
        return
    width, height = view.getSize()
    points = [view.getPointOnViewport(box.getPoint(i)) for i in range(8)]
    if first or any(not (0 <= x <= width and 0 <= y <= height) for x, y in points):
        view.fitAll()


def new_document(name="Part"):
    doc = App.newDocument(str(name))
    doc.Label = str(name)
    return {"document": doc.Label}


def _body(name=None):
    doc = _doc()
    if name:
        obj = _object(name)
        if not obj.isDerivedFrom("PartDesign::Body"):
            raise Problem(f"{name} is not a body.")
        return obj
    view = Gui.ActiveDocument.ActiveView
    active = view.getActiveObject("pdbody") if hasattr(view, "getActiveObject") else None
    if active is not None and active.Document == doc:
        return active
    bodies = [o for o in doc.Objects if o.isDerivedFrom("PartDesign::Body")]
    if len(bodies) > 1:
        raise Problem("Several bodies exist. Say which: " + ", ".join(b.Name for b in bodies))
    return bodies[0] if bodies else _new_body("Body")


def _new_body(label):
    body = _doc().addObject("PartDesign::Body", "Body")
    body.Label = label
    view = Gui.ActiveDocument.ActiveView
    if hasattr(view, "setActiveObject"):
        view.setActiveObject("pdbody", body)
    return body


def create_body(label="Body"):
    with _step("new body"):
        body = _new_body(str(label))
    return _line(body)


def _origin(body, role):
    return [o for o in body.Origin.OriginFeatures if o.Role == role][0]


def _support(body, on):
    if on in ("XY", "XZ", "YZ"):
        return _origin(body, on + "_Plane"), ""
    if not isinstance(on, dict) or "object" not in on:
        raise Problem('"on" must be XY, XZ, YZ or {"object": name, "face": "Face1"}.')
    obj, face = _object(on["object"]), str(on.get("face", ""))
    if obj.isDerivedFrom("PartDesign::Body"):
        obj = obj.Tip
    if face:
        if not face.startswith("Face") or not isinstance(
                _element(obj, face).Surface, Part.Plane):
            raise Problem(f"{face} is not a flat face.")
    return obj, face


def _element(obj, name):
    try:
        return obj.Shape.getElement(str(name))
    except Exception:
        raise Problem(f"{obj.Name} has no element {name}.") from None


# sketches
SIDES = ("bottom", "right", "top", "left")
POINTS = {"start": 1, "end": 2, "center": 3}
FIXED = {"origin": (-1, 1), "x_axis": (-1, 0), "y_axis": (-2, 0)}


def _xy(point):
    x, y = point
    return V(float(x), float(y), 0)


def _add_geometry(sketch, items, ids):
    """Draw the items; ids maps the given names to geometry numbers."""
    def add(shape, name, construction):
        number = sketch.addGeometry(shape, construction)
        if name in ids or name in FIXED:
            raise Problem(f"The id {name!r} is used twice.")
        ids[name] = number
        return number

    def chain(corners, names, construction):
        lines = [add(Part.LineSegment(a, b), n, construction)
                 for a, b, n in zip(corners, corners[1:] + corners[:1], names)]
        for a, b in zip(lines, lines[1:] + lines[:1]):
            sketch.addConstraint(Sketcher.Constraint("Coincident", a, 2, b, 1))
        return lines

    for item in items:
        kind, helper = item.get("type"), bool(item.get("construction"))
        name = str(item.get("id") or f"g{sketch.GeometryCount}")
        if kind == "line":
            add(Part.LineSegment(_xy(item["from"]), _xy(item["to"])), name, helper)
        elif kind == "circle":
            add(Part.Circle(_xy(item["center"]), V(0, 0, 1), float(item["radius"])), name, helper)
        elif kind == "arc":
            circle = Part.Circle(_xy(item["center"]), V(0, 0, 1), float(item["radius"]))
            add(Part.ArcOfCircle(circle, math.radians(item["start_angle"]),
                                 math.radians(item["end_angle"])), name, helper)
        elif kind == "point":
            add(Part.Point(_xy(item["at"])), name, helper)
        elif kind == "rectangle":
            corner, w, h = _xy(item["corner"]), float(item["width"]), float(item["height"])
            if w <= 0 or h <= 0:
                raise Problem("A rectangle needs a positive width and height.")
            corners = [corner, corner + V(w, 0, 0), corner + V(w, h, 0), corner + V(0, h, 0)]
            lines = chain(corners, [f"{name}.{side}" for side in SIDES], helper)
            for index, line in enumerate(lines):
                sketch.addConstraint(
                    Sketcher.Constraint("Vertical" if index % 2 else "Horizontal", line))
        elif kind == "polygon":
            corners = [_xy(p) for p in item["points"]]
            if len(corners) < 3:
                raise Problem("A polygon needs at least 3 points.")
            chain(corners, [f"{name}.{i}" for i in range(len(corners))], helper)
        else:
            raise Problem(f"Unknown geometry type {kind!r}.")


def _entity(sketch, ids, text):
    """'plate.bottom', 'hole.center', 'g3.start', 'origin', 'x_axis' ..."""
    text = str(text)
    if text in FIXED:
        return relations.entity(sketch, *FIXED[text])
    name, _dot, end = text.rpartition(".")
    if text in ids:
        name, pos = text, 0
    elif end in POINTS:
        pos = POINTS[end]
    else:
        raise Problem(f"Unknown sketch entity {text!r}. Known: {', '.join([*ids, *FIXED])}, "
                      "with .start, .end or .center for points.")
    if name not in ids:
        raise Problem(f"Unknown sketch entity {name!r}. Known: {', '.join([*ids, *FIXED])}.")
    kind = relations.geometry(sketch, ids[name]).TypeId
    if kind == "Part::GeomPoint":
        pos = 1
    return relations.entity(sketch, ids[name], pos)


def _solved(sketch, what):
    small = relations._collapsed(sketch)
    if sketch.solve() != 0 or small:
        raise Problem(f"{what} contradicts the rest of the sketch or over-defines it.")


def _add_relations(sketch, items, ids):
    for item in items:
        key = item.get("type")
        entities = [_entity(sketch, ids, e) for e in item["entities"]]
        fitting = relations.applicable(sketch, entities)
        if key not in fitting:
            raise Problem(f"The relation {key!r} does not fit {item['entities']}. "
                          f"Fitting: {', '.join(fitting) or 'none'}.")
        drop, new = relations._build(sketch, key, entities)
        for index in sorted(drop, reverse=True):
            sketch.delConstraint(index)
        sketch.addConstraint(new)
        _solved(sketch, f"The relation {key} on {item['entities']}")


def _dimension(sketch, kind, entities, value):
    make, count = Sketcher.Constraint, len(entities)
    kinds = [e.kind for e in entities]
    if kind in ("radius", "diameter") and count == 1 and kinds[0] in relations.ROUND:
        return make(kind.capitalize(), entities[0].geo, value)
    if kind == "angle" and kinds == ["line"]:
        return make("Angle", entities[0].geo, math.radians(value))
    if kind == "angle" and kinds == ["line", "line"]:
        a, b = entities
        return make("Angle", a.geo, 1, b.geo, 1, math.radians(value))
    name = {"distance": "Distance", "horizontal": "DistanceX", "vertical": "DistanceY"}.get(kind)
    if name and kinds == ["line"]:
        first, second = [relations.entity(sketch, entities[0].geo, p) for p in (1, 2)]
    elif name and kinds == ["point", "point"]:
        first, second = entities
    elif name == "Distance" and sorted(kinds) == ["line", "point"]:
        point, line = sorted(entities, key=lambda e: e.kind != "point")
        return make("Distance", point.geo, point.pos, line.geo, value)
    else:
        raise Problem(f"The dimension {kind!r} does not fit {', '.join(kinds)}.")
    if name != "Distance":  # FreeCAD measures from left to right and from bottom to top
        axis = 0 if name == "DistanceX" else 1
        a, b = (sketch.getPoint(e.geo, e.pos)[axis] for e in (first, second))
        if a > b:
            first, second = second, first
    return make(name, first.geo, first.pos, second.geo, second.pos, value)


def _add_dimensions(sketch, items, ids):
    for item in items:
        kind, value = item.get("type"), float(item["value"])
        entities = [_entity(sketch, ids, e) for e in item["entities"]]
        if value <= 0 and kind != "angle":
            raise Problem("A dimension must be greater than 0. For 0 use the relation coincident.")
        index = sketch.addConstraint(_dimension(sketch, kind, entities, value))
        if item.get("name"):
            sketch.renameConstraint(index, str(item["name"]))
        _solved(sketch, f"The dimension {kind} {value} on {item['entities']}")


def _describe_sketch(sketch):
    place = sketch.getGlobalPlacement()
    turn = place.Rotation
    shapes = {}
    for index, g in enumerate(sketch.Geometry):
        entry = {"kind": type(g).__name__}
        for key, attribute in (("from", "StartPoint"), ("to", "EndPoint"), ("center", "Center")):
            if hasattr(g, attribute):
                entry[key] = _numbers(getattr(g, attribute))[:2]
        if hasattr(g, "Radius"):
            entry["radius"] = round(g.Radius, 4)
        if sketch.getConstruction(index):
            entry["construction"] = True
        shapes[f"g{index}"] = entry
    dimensions, others = {}, {}
    for index, c in enumerate(sketch.Constraints):
        if c.Type in ("Distance", "DistanceX", "DistanceY", "Radius", "Diameter", "Angle"):
            value = math.degrees(c.Value) if c.Type == "Angle" else c.Value
            dimensions[c.Name or f"d{index}"] = {"type": c.Type, "value": round(value, 4)}
        else:
            others[c.Type] = others.get(c.Type, 0) + 1
    return {"origin": _numbers(place.Base), "x_direction": _numbers(turn.multVec(V(1, 0, 0))),
            "y_direction": _numbers(turn.multVec(V(0, 1, 0))),
            "normal": _numbers(turn.multVec(V(0, 0, 1))), "geometry": shapes,
            "dimensions": dimensions, "relations": others,
            **({"degrees_of_freedom": sketch.DoF} if sketch.solve() == 0 else {"unsolved": True})}


def _fill(sketch, geometry, given_relations, dimensions, ids):
    _add_geometry(sketch, geometry, ids)
    _add_relations(sketch, given_relations, ids)
    _add_dimensions(sketch, dimensions, ids)


def create_sketch(on, geometry, relations=(), dimensions=(), body=None, offset=0, label=None):
    ids = {}
    with _step("sketch"):
        owner = _body(body)
        support, face = _support(owner, on)
        sketch = owner.newObject("Sketcher::SketchObject", "Sketch")
        sketch.AttachmentSupport = [(support, face)]
        sketch.MapMode = "FlatFace"
        sketch.AttachmentOffset = App.Placement(V(0, 0, float(offset)), App.Rotation())
        if label:
            sketch.Label = str(label)
        _checked(sketch)
        _fill(sketch, geometry, relations, dimensions, ids)
        _checked(sketch)
    return {**_line(sketch), "ids": {k: f"g{v}" for k, v in ids.items()},
            "sketch": _describe_sketch(sketch)}


def edit_sketch(sketch, geometry=(), relations=(), dimensions=(), set_dimensions=None):
    obj = _object(sketch)
    if not workflow.is_sketch(obj):
        raise Problem(f"{sketch} is not a sketch.")
    ids = {f"g{i}": i for i in range(obj.GeometryCount)}
    with _step("change sketch"):
        for name, value in (set_dimensions or {}).items():
            index = next((i for i, c in enumerate(obj.Constraints)
                          if name in (c.Name or f"d{i}", f"d{i}")), None)
            if index is None or name not in _describe_sketch(obj)["dimensions"]:
                raise Problem(f"The sketch has no dimension {name!r}.")
            angle = obj.Constraints[index].Type == "Angle"
            obj.setDatum(index, math.radians(value) if angle else float(value))
            _solved(obj, f"The value {value} for {name}")
        _fill(obj, geometry, relations, dimensions, ids)
        _checked(obj)
        _all_valid(obj.Document)
    return {**_line(obj), "sketch": _describe_sketch(obj)}


def _all_valid(doc):
    doc.recompute()
    broken = [o for o in doc.Objects if not o.isValid()]
    if broken:
        raise Problem("This would break " + ", ".join(
            f"{o.Name} ({o.getStatusString()})" for o in broken))


# features
SKETCH_FEATURES = {
    "extrude_boss": "Pad", "extrude_cut": "Pocket", "revolve_boss": "Revolution",
    "revolve_cut": "Groove"}


def _owner(obj):
    body = workflow._body_of(obj)
    if body is None:
        raise Problem(f"{obj.Name} is not inside a body.")
    return body


def _axis(sketch, body, name):
    if name in ("sketch_x", "sketch_y"):
        return sketch, ["H_Axis" if name == "sketch_x" else "V_Axis"]
    if name in ("x", "y", "z"):
        return _origin(body, name.upper() + "_Axis"), [""]
    raise Problem("axis must be sketch_x, sketch_y, x, y or z.")


def _settle_names(feature):
    """FreeCAD names faces and edges differently in the first few calculations. Later
    features would lose their edges at the first change, so calculate until names stay."""
    for _i in range(6):
        names = feature.Shape.ElementReverseMap
        feature.touch()
        feature.Document.recompute()
        if feature.Shape.ElementReverseMap == names:
            return


def _finish(feature, body, label, before=None, sketch=None):
    if label:
        feature.Label = str(label)
    _checked(feature)
    if feature.Shape.isNull() or not feature.Shape.Solids:
        raise Problem("The result would be empty.")
    old = before.Shape if before is not None and hasattr(before, "Shape") else None
    if old and abs(feature.Shape.Volume - old.Volume) < 1e-6:
        raise Problem("The feature changes nothing. It may point away from the solid: "
                      "try reversed or another plane, or check where the sketch lies.")
    _settle_names(feature)
    for obj in (before, sketch):
        if obj is not None:
            obj.Visibility = False
    feature.Visibility = True
    solids = [o for o in feature.Document.Objects if o.isDerivedFrom("PartDesign::Feature")
              and not o.isDerivedFrom("PartDesign::Plane")]
    _show(feature, first=len(solids) == 1)
    return {**inspect_object(feature.Name, elements=False), "body": body.Name}


def create_feature(type, sketch=None, length=None, through_all=False, symmetric=False,
                   reversed=False, angle=360, axis=None, body=None, edges=(), faces=(), size=None,
                   features=(), count=None, spacing=None, plane=None, label=None):
    with _step(type.replace("_", " ")):
        if type in SKETCH_FEATURES:
            return _sketch_feature(type, sketch, length, through_all, symmetric, reversed, angle,
                                   axis, label)
        owner = _body(body)
        before = owner.Tip
        if before is None or not hasattr(before, "Shape") or before.Shape.isNull():
            raise Problem("The body has no solid yet.")
        if type in ("fillet", "chamfer", "shell"):
            names = [str(n) for n in (faces if type == "shell" else [*edges, *faces])]
            if not names or size is None:
                raise Problem(f"{type} needs {'faces' if type == 'shell' else 'edges'} and size.")
            for name in names:
                _element(before, name)
            kind = {"fillet": "Fillet", "chamfer": "Chamfer", "shell": "Thickness"}[type]
            feature = owner.newObject("PartDesign::" + kind, kind)
            feature.Base = (before, names)
            setattr(feature, {"fillet": "Radius", "chamfer": "Size", "shell": "Value"}[type],
                    float(size))
            if type == "shell":
                feature.Reversed = True  # walls inside the given outer shape
            return _finish(feature, owner, label, before)
        originals = [_object(n) for n in features]
        if not originals:
            raise Problem(f"{type} needs the features to repeat.")
        if type == "mirror":
            feature = owner.newObject("PartDesign::Mirrored", "Mirrored")
            feature.Originals = originals
            feature.MirrorPlane = (_support(owner, plane)[0], [_support(owner, plane)[1]])
        elif type in ("linear_pattern", "circular_pattern"):
            if not count or int(count) < 2:
                raise Problem("count must be at least 2.")
            linear = type == "linear_pattern"
            feature = owner.newObject(
                "PartDesign::" + ("LinearPattern" if linear else "PolarPattern"), "Pattern")
            feature.Originals = originals
            line = _axis(None, owner, axis)
            if linear:
                if not spacing:
                    raise Problem("linear_pattern needs spacing.")
                feature.Direction = line
                feature.Length = float(spacing) * (int(count) - 1)
            else:
                feature.Axis = line
                feature.Angle = float(angle)
            feature.Occurrences = int(count)
            feature.Reversed = bool(reversed)
        else:
            raise Problem(f"Unknown feature type {type!r}.")
        owner.Tip = feature
        return _finish(feature, owner, label, before)


def _sketch_feature(type, sketch, length, through_all, symmetric, reverse, angle, axis, label):
    profile = _object(sketch)
    if not workflow.is_sketch(profile):
        raise Problem(f"{sketch} is not a sketch.")
    body, kind = _owner(profile), SKETCH_FEATURES[type]
    before = body.Tip
    old = before.Shape.Volume if before is not None and hasattr(before, "Shape") else 0
    if type.endswith("cut") and not old:
        raise Problem("There is no solid to cut yet.")
    feature = body.newObject("PartDesign::" + kind, kind)
    feature.Profile = profile
    if type.startswith("extrude"):
        if through_all and type == "extrude_cut":
            feature.Type = "ThroughAll"
        elif length is None or float(length) <= 0:
            raise Problem("length must be greater than 0"
                          + (" unless through_all is set." if type == "extrude_cut" else "."))
        else:
            feature.Length = float(length)
    else:
        feature.ReferenceAxis = _axis(profile, body, axis or "sketch_y")
        feature.Angle = float(angle)
    if symmetric:
        if hasattr(feature, "SideType"):
            feature.SideType = "Symmetric"
        else:
            feature.Midplane = True
    feature.Reversed = bool(reverse)
    return _finish(feature, body, label, before, profile)


def set_values(object, values):
    obj = _object(object)
    with _step("change values"):
        for name, value in values.items():
            if name not in obj.PropertiesList:
                raise Problem(f"{obj.Name} has no property {name!r}.")
            kind = obj.getTypeIdOfProperty(name)
            if "ReadOnly" in obj.getEditorMode(name) or "File" in kind or "Python" in kind:
                raise Problem(f"{name} cannot be changed.")
            if kind == "App::PropertyPlacement":
                turn = App.Rotation(V(*value.get("axis", (0, 0, 1))), float(value.get("angle", 0)))
                value = App.Placement(V(*value.get("position", (0, 0, 0))), turn)
            elif kind.startswith("App::PropertyVector"):
                value = V(*value)
            elif "Link" in kind:
                value = [_object(v) for v in value] if isinstance(value, list) else _object(value)
            try:
                setattr(obj, name, value)
            except Exception as error:
                raise Problem(f"{name}: {error}") from None
        _all_valid(obj.Document)
    return inspect_object(obj.Name, elements=False)


def show_objects(show=(), hide=()):
    for names, visible in ((show, True), (hide, False)):
        for obj in [_object(n) for n in names]:
            obj.Visibility = visible
    return "Done."


def _users(obj, doomed):
    """Objects that need obj. A body gives the next feature a new base by itself."""
    for user in set(obj.InList) - doomed:
        for name in user.PropertiesList:
            if name in ("BaseFeature", "Group", "Tip") or "Link" not in user.getTypeIdOfProperty(name):
                continue
            value = getattr(user, name)
            items = value if isinstance(value, (list, tuple)) else [value]
            if any(i == obj or (isinstance(i, tuple) and i and i[0] == obj) for i in items):
                yield user.Name


def delete_objects(names):
    objects = list(dict.fromkeys(_object(n) for n in names))
    doomed = set(objects)
    for obj in objects:
        doomed.update(obj.OutListRecursive if obj.isDerivedFrom("PartDesign::Body") else [])
    users = {u for obj in objects for u in _users(obj, doomed)}
    if users:  # before any change, since FreeCAD does not fully undo a removal from a body
        raise Problem("Still needed by " + ", ".join(sorted(users)) + ". Delete those too, first.")
    with _step("delete"):
        for obj in objects:
            doomed = obj.Name
            if obj.isDerivedFrom("PartDesign::Body"):
                obj.removeObjectsFromDocument()
            body = workflow._body_of(obj)
            if body is not None:
                body.removeObject(obj)
            obj.Document.removeObject(doomed)
        _all_valid(_doc())
    return "Deleted."


def undo(steps=1):
    doc = _doc()
    editing = Gui.ActiveDocument.getInEdit() if Gui.ActiveDocument else None
    if Gui.Control.activeDialog() or (editing and not editing.TypeId.startswith("AssemblyGui::")):
        raise Problem("The user is editing something in FreeCAD. Ask them to finish that first.")
    names = list(doc.UndoNames)[:max(1, int(steps))]
    foreign = [n for n in names if not n.startswith("Claude: ")]
    if foreign:
        raise Problem(f"Only your own steps can be undone. The user's step {foreign[0]!r} is "
                      "in between.")
    if not names:
        raise Problem("There is nothing to undo.")
    for _name in names:
        doc.undo()
    doc.recompute()
    return {"undone": names}


# assemblies
def create_assembly(parts, label="Assembly"):
    objects = [_object(n) for n in parts]
    command("Assembly_CreateAssembly")  # loads the module
    with _step("assembly") as doc:
        assembly = doc.addObject("Assembly::AssemblyObject", "Assembly")
        assembly.Label = str(label)
        assembly.newObject("Assembly::JointGroup", "Joints")
        added = _insert(assembly, objects)
    _show(assembly)
    return {**_line(assembly), "components": added}


def _insert(assembly, objects):
    added = {}
    for obj in objects:
        link = assembly.newObject("App::Link", obj.Name + "_part")
        link.LinkedObject = obj
        link.Label = obj.Label
        obj.Visibility = False
        added[link.Name] = obj.Name
    return added


def _assembly(name):
    obj = _object(name)
    if not obj.isDerivedFrom("Assembly::AssemblyObject"):
        raise Problem(f"{name} is not an assembly.")
    return obj


def add_parts(assembly, parts):
    owner, objects = _assembly(assembly), [_object(n) for n in parts]
    with _step("add parts"):
        added = _insert(owner, objects)
    return {"components": added}


def add_mate(assembly, type, entities, value=None):
    owner = _assembly(assembly)
    if type not in mates.TABLE or type in ("hinge", "slider", "other"):
        raise Problem(f"Unknown mate {type!r}.")
    if type in ("distance", "angle", "path") and value is None:
        raise Problem(f"{type} needs a value.")
    if Gui.Control.activeDialog():
        raise Problem("The user is editing something in FreeCAD. Ask them to finish that first.")
    if mates.active_assembly() != owner:
        if Gui.ActiveDocument.getInEdit() is not None:
            raise Problem("The user is editing something in FreeCAD. "
                          "Ask them to finish that first.")
        Gui.ActiveDocument.setEdit(owner)  # as FreeCAD's own joints need it
    picked, utils = [], mates._modules()[1]
    for item in entities:
        part, element = _object(item["component"]), str(item["element"])
        _element(part, element)
        path = element
        target = part.getLinkedObject()
        if target.isDerivedFrom("PartDesign::Body") and target.Tip is not None:
            path = f"{target.Tip.Name}.{element}"
        ref = [part, [path, path]]
        picked.append(mates.Entity(ref, mates._kind(utils, ref)))
    fitting = mates.applicable(owner, picked)
    if type not in fitting:
        raise Problem(f"The mate {type!r} does not fit these. "
                      f"Fitting: {', '.join(fitting) or 'none'}.")
    count = len(owner.Document.Objects)
    message = mates.apply(owner, type, picked, None if value is None else float(value),
                          "Claude: mate " + type)
    if len(owner.Document.Objects) == count:
        raise Problem(message or "The mate was not added.")
    places = {o.Name: _value(o.Placement) for o in _children(owner) if hasattr(o, "Placement")
              and o.isDerivedFrom("App::Link")}
    return {"added": type, "note": message, "components": places}


# code
def run_python(code):
    if not python_allowed:
        raise Problem("Python is switched off. If the other tools are not enough, tell the user "
                      "they can allow it in the menu of the Claude button in FreeCAD.")
    output = io.StringIO()
    names = {"App": App, "FreeCAD": App, "Gui": Gui, "FreeCADGui": Gui, "Part": Part,
             "Sketcher": Sketcher, "doc": App.ActiveDocument, "__name__": "claude"}
    doc = App.ActiveDocument
    if doc:
        doc.openTransaction("Claude: Python")
    try:
        with contextlib.redirect_stdout(output):
            exec(compile(code, "<claude>", "exec"), names)
        if doc and doc.Name in App.listDocuments():
            doc.recompute()
            doc.commitTransaction()
    except BaseException as error:
        if doc and doc.Name in App.listDocuments():
            doc.abortTransaction()
        lines = traceback.format_exception_only(error)
        raise Problem(output.getvalue()[-5000:] + "".join(lines)) from None
    return output.getvalue()[-20000:] or "Done, nothing printed."


TOOLS = {f.__name__: f for f in (
    get_model, inspect_object, take_picture, new_document, create_body, create_sketch, edit_sketch,
    create_feature, set_values, show_objects, delete_objects, undo, create_assembly, add_parts,
    add_mate, run_python)}


LOOKING = ("get_model", "inspect_object", "take_picture")


def run(tool, arguments):
    """Answer one request in MCP's form."""
    failed = True
    try:
        if tool not in TOOLS or not isinstance(arguments, dict):
            raise Problem(f"Unknown tool {tool!r}.")
        result, failed = TOOLS[tool](**arguments), False
    except Problem as problem:
        result = str(problem)
    except (TypeError, KeyError, ValueError, AttributeError) as error:
        result = f"The input does not fit: {type(error).__name__}: {error}"
    except Exception as error:  # FreeCAD's own kernel errors
        result = f"FreeCAD reports: {error}"
    if isinstance(result, dict) and "content" in result:
        return {**result, "isError": False}
    text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
    return {"content": [{"type": "text", "text": text}], "isError": failed}
