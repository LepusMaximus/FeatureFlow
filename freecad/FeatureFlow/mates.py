# SPDX-License-Identifier: LGPL-2.1-or-later
"""Assembly mates by SolidWorks' rules, stored as normal FreeCAD joints.

Same interface as relations.py: selected, applicable, existing, apply, remove.
A coincident mate is FreeCAD's distance joint at 0, which leaves the part free to
slide, and a lock keeps the parts where they are. Width, symmetric and path have no
FreeCAD counterpart: they are built from ordinary joints and marked with extra
properties, so files still open and solve without the addon.
"""
import math
from collections import namedtuple

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtWidgets

from .catalog import N, command, tr

# ref is FreeCAD's joint reference: [component, [element path, element path]]
Entity = namedtuple("Entity", "ref kind")

TABLE = {  # key: (label, icon)
    "coincident": (N("Coincident"), "Constraint_PointOnPoint"),
    "concentric": (N("Concentric"), "Constraint_Concentric"),
    "tangent": (N("Tangent"), "Constraint_Tangent"),
    "parallel": (N("Parallel"), "Assembly_CreateJointParallel"),
    "perpendicular": (N("Perpendicular"), "Assembly_CreateJointPerpendicular"),
    "lock": (N("Lock"), "Assembly_CreateJointFixed"),
    "distance": (N("Distance"), "Assembly_CreateJointDistance"),
    "angle": (N("Angle"), "Assembly_CreateJointAngle"),
    "width": (N("Width"), "Assembly_CreateJointSlider"),
    "symmetric": (N("Symmetric"), "Constraint_Symmetric"),
    "path": (N("Path"), "Sketcher_CreateBSpline"),
    # Only shown for existing joints:
    "hinge": (N("Hinge"), "Assembly_CreateJointRevolute"),
    "slider": (N("Slider"), "Assembly_CreateJointSlider"),
    "other": (N("Mechanical Mate"), "Assembly_CreateJointScrew"),
}
_FITS = {
    ("plane", "plane"): "coincident parallel perpendicular distance angle",
    ("line", "line"): "coincident parallel perpendicular distance angle",
    ("line", "plane"): "coincident parallel perpendicular distance",
    ("cylinder", "cylinder"): "concentric tangent parallel perpendicular",
    ("cylinder", "plane"): "tangent parallel perpendicular distance",
    ("cylinder", "line"): "concentric parallel perpendicular",
    ("circle", "cylinder"): "concentric",
    ("circle", "circle"): "concentric",
    ("circle", "plane"): "parallel perpendicular",
    ("plane", "sphere"): "tangent distance",
    ("sphere", "sphere"): "concentric tangent",
    ("plane", "point"): "coincident distance",
    ("line", "point"): "coincident distance",
    ("point", "point"): "coincident distance",
}
_AXIS = ("line", "cylinder")  # their joint Z axis runs along them, not normal to them
_ROUND = ("cylinder", "sphere")
_Z = App.Vector(0, 0, 1)


def _modules():
    command("Assembly_CreateAssembly")  # loads the Assembly module
    import JointObject
    import UtilsAssembly

    return JointObject, UtilsAssembly


def active_assembly():
    if Gui.ActiveDocument is None:
        return None
    vobj = Gui.ActiveDocument.getInEdit()
    if vobj is None or not vobj.TypeId.startswith("AssemblyGui::"):
        return None
    return _modules()[1].activeAssembly()


def _kind(utils, ref):
    obj = utils.getObject(ref)
    name = utils.getElementName(ref[1][0])
    if obj is None:
        return None
    for base, kind in (("Plane", "plane"), ("Line", "line"), ("Point", "point")):
        if (obj.isDerivedFrom("App::" + base) or obj.TypeId == "PartDesign::" + base
                or obj.TypeId == "Part::Datum" + base):
            return kind
    if not name or not hasattr(obj, "Shape"):
        return None
    if name.startswith("Vertex"):
        return "point"
    try:
        element = obj.Shape.getElement(name)
        if name.startswith("Edge"):
            return {"Part::GeomLine": "line",
                    "Part::GeomCircle": "circle"}.get(element.Curve.TypeId, "curve")
        return {"Part::GeomPlane": "plane", "Part::GeomCylinder": "cylinder",
                "Part::GeomSphere": "sphere"}.get(element.Surface.TypeId)
    except Exception:  # element without a simple curve or surface
        return None


def selected(assembly):
    _joints, utils = _modules()
    found = []
    for item in Gui.Selection.getSelectionEx("*", 0):
        for sub in item.SubElementNames:
            resolved = item.Object.resolveSubElement(sub, True)
            sub = utils.fixBodyExtraFeatureInSub(item.Object.Document.Name, resolved[2])
            component, path = utils.getComponentReference(assembly, item.Object, sub)
            if component is None:
                return None
            ref = [component, [path, path]]
            found.append(Entity(ref, _kind(utils, ref)))
    return found


def _part(entity):
    return entity.ref[0].Name


def _width_pairs(entities):
    """Two parallel faces on each of two parts: ((a1, a2), (b1, b2)), or None."""
    if len(entities) != 4 or any(e.kind != "plane" for e in entities):
        return None
    first = [e for e in entities if _part(e) == _part(entities[0])]
    second = [e for e in entities if _part(e) != _part(entities[0])]
    if len(first) != 2 or len({_part(e) for e in second}) != 1:
        return None
    _joints, utils = _modules()
    for pair in (first, second):
        points, axes = _pose(utils, pair)
        if abs(abs(axes[0].dot(axes[1])) - 1) > 1e-7 or abs(
                (points[1] - points[0]).dot(axes[0])) < 1e-6:
            return None
    return first, second


def _mirror(entities):
    """(symmetry plane, first, second), or None. A reference plane wins over a face."""
    if len(entities) != 3 or len({_part(e) for e in entities}) != 3:
        return None
    found = []
    for plane in entities:
        a, b = [e for e in entities if e is not plane]
        if plane.kind == "plane" and a.kind == b.kind in (
                "plane", "point", "cylinder", "sphere"):
            found.append((plane, a, b))
    found.sort(key=lambda f: not f[0].ref[1][0].endswith("."))
    return found[0] if found else None


def _path(entities):
    """(edges, vertex) when a point of one part and connected edges of another are set."""
    points = [e for e in entities if e.kind == "point"]
    edges = [e for e in entities if e.kind in ("line", "circle", "curve")]
    if (len(points) != 1 or not edges or len(points) + len(edges) != len(entities)
            or len({_part(e) for e in edges}) != 1 or _part(edges[0]) == _part(points[0])
            or any(e.ref[1][0].endswith(".") for e in edges)):  # an endless datum axis
        return None
    if len(Part.sortEdges(_edge_shapes(_modules()[1], [e.ref for e in edges]))) != 1:
        return None
    return edges, points[0]


def applicable(_assembly, entities):
    keys = []
    if len(entities) == 2 and _part(entities[0]) != _part(entities[1]):
        kinds = tuple(sorted(e.kind or "" for e in entities))
        keys = _FITS.get(kinds, "").split() + ["lock"]
    if _width_pairs(entities):
        keys.append("width")
    if _mirror(entities):
        keys.append("symmetric")
    if _path(entities):
        keys.append("path")
    return [k for k in TABLE if k in keys]


def _joint_list(assembly):
    """Joints without creating FreeCAD's joint folder as a side effect."""
    for obj in assembly.OutList:
        if obj.TypeId == "Assembly::JointGroup":
            return list(obj.Group)
    return []


def _value(joint):
    value = joint.Angle if joint.JointType == "Angle" else joint.Distance
    return abs(getattr(value, "Value", value))


def _name(utils, joint):
    if getattr(joint, "FeatureFlowMate", ""):
        return joint.FeatureFlowMate
    kinds = [_kind(utils, r) for r in (joint.Reference1, joint.Reference2)]
    if joint.JointType == "Distance":
        if _value(joint) > 1e-7:
            return "distance"
        round_faces = [k for k in kinds if k in ("cylinder", "sphere")]
        return "tangent" if round_faces and "point" not in kinds else "coincident"
    if joint.JointType in ("Parallel", "Perpendicular"):
        other = {"Parallel": "Perpendicular", "Perpendicular": "Parallel"}
        name = other[joint.JointType] if _swapped(kinds) else joint.JointType
        return name.lower()
    return {"Fixed": "lock", "Cylindrical": "concentric", "Ball": "concentric",
            "Angle": "angle", "Revolute": "hinge", "Slider": "slider"}.get(
                joint.JointType, "other")


def _real_joints(assembly):
    """Joints with two parts, so without the grounded marks."""
    for joint in _joint_list(assembly):
        refs = [getattr(joint, n, None) for n in ("Reference1", "Reference2")]
        if all(refs) and all(r[0] for r in refs):
            yield joint


def _group(assembly, joint):
    """All joints that make up the same mate."""
    group = getattr(joint, "FeatureFlowGroup", "")
    if not group:
        return [joint]
    return [j for j in _real_joints(assembly) if getattr(j, "FeatureFlowGroup", "") == group]


def existing(assembly, entities):
    """Mates between the selected parts, or all mates of a single one."""
    _joints, utils = _modules()
    parts = {_part(e) for e in entities}
    result = []
    for joint in _real_joints(assembly):
        group = _group(assembly, joint)
        if joint != group[0]:
            continue
        ends = {j_ref[0].Name for j in group for j_ref in (j.Reference1, j.Reference2)}
        if (len(parts) == 1 and parts & ends) or (len(parts) > 1 and (
                parts <= ends or ends <= parts)):
            result.append((joint.Name, _name(utils, joint)))
    return result


def _swapped(kinds):
    """A line parallel to a plane is perpendicular to the plane's normal."""
    return sum(k in _AXIS for k in kinds) == 1


def _global(utils, ref, ignore_vertex=False):
    return utils.getJcsGlobalPlc(utils.findPlacement(ref, ignore_vertex), ref)


def _pose(utils, entities, joint=None):
    """Reference points and joint axes of both entities in the assembly.

    With a joint, its own connectors, which include offsets.
    """
    if joint is None:
        plcs = [_global(utils, e.ref, True) for e in entities]
    else:
        plcs = [utils.getJcsGlobalPlc(joint.Placement1, joint.Reference1),
                utils.getJcsGlobalPlc(joint.Placement2, joint.Reference2)]
    return [p.Base for p in plcs], [p.Rotation.multVec(_Z).normalize() for p in plcs]


def _radii(utils, entities):
    total = 0.0
    for e in entities:
        if e.kind in _ROUND:
            name = utils.getElementName(e.ref[1][0])
            total += utils.getObject(e.ref).Shape.getElement(name).Surface.Radius
    return total


def _offset(entities, points, axes):
    """Vector from the first to the second entity that a distance refers to."""
    kinds = [e.kind for e in entities]
    gap = points[1] - points[0]
    if "plane" in kinds:
        n = axes[kinds.index("plane")]
        return n * gap.dot(n)
    for i, kind in enumerate(kinds):
        if kind in _AXIS or kind == "circle":
            return gap - axes[i] * gap.dot(axes[i])
    return gap


def _goal(key, entities, value):
    """(axes angle in degrees or None, distance or None) that the mate asks for."""
    kinds = [e.kind for e in entities]
    if key == "angle":
        return value, None
    if key in ("parallel", "perpendicular"):
        return (90.0 if (key == "perpendicular") != _swapped(kinds) else 0.0), None
    free = any(k in ("point", "sphere") for k in kinds)
    turn = None if free else (90.0 if _swapped(kinds) else 0.0)
    return turn, value if key in ("distance", "symmetric") else 0.0


def _target_distance(utils, key, entities, distance):
    return distance if key == "concentric" else distance + _radii(utils, entities)


def _satisfied(utils, joint, key, entities, value):
    angle, distance = _goal(key, entities, value)
    points, axes = _pose(utils, entities, joint)
    if angle is not None:
        now = math.degrees(axes[0].getAngle(axes[1]))
        if min(abs(now - angle), abs(180 - now - angle)) > 1e-3:
            return False
    if distance is None:
        return True
    want = _target_distance(utils, key, entities, distance)
    return abs(_offset(entities, points, axes).Length - want) < 1e-4


def _entities_of(utils, joint):
    refs = (joint.Reference1, joint.Reference2)
    if getattr(joint, "FeatureFlowMate", "") == "path":
        return [Entity(r, "point") for r in refs]  # a point on the path
    return [Entity(r, _kind(utils, r)) for r in refs]


def _all_satisfied(utils, assembly):
    """FreeCAD's solver reports success for contradicting joints, so look ourselves."""
    for joint in _real_joints(assembly):
        if getattr(joint, "Suppressed", False):
            continue
        entities = _entities_of(utils, joint)
        key = _name(utils, joint)
        if tuple(sorted(e.kind or "" for e in entities)) not in _FITS:
            continue
        if key in ("hinge", "slider", "other", "lock"):
            continue
        if not _satisfied(utils, joint, key, entities, _value(joint)):
            return False
    return True


def _moving_group(assembly, joint, entities):
    """Index of the part to move and everything hanging on it; None if both are held."""
    movable = _modules()[1].getMovablePartsWithin(assembly)
    joint.Suppressed = True
    held = [e.ref[0] not in movable or assembly.isPartConnected(e.ref[0]) for e in entities]
    joint.Suppressed = False
    for index in (1, 0):
        if not held[index]:
            part = entities[index].ref[0]
            return index, [part] + [
                p for p in assembly.getDownstreamParts(part, joint) if p != part]
    return None, []


def _transform(parts, placement):
    for part in parts:
        part.Placement = placement * part.Placement


def _turn(parts, axis, degrees, center):
    _transform(parts, App.Placement(App.Vector(), App.Rotation(axis, degrees), center))


def _move_into_place(utils, assembly, joint, key, entities, value, side=0):
    """Shortest move that meets the mate, so the solver starts from a solution.

    side: +1 or -1 to put the second entity on that side of the first, a plane.
    """
    index, parts = _moving_group(assembly, joint, entities)
    if index is None:
        return
    angle, distance = _goal(key, entities, value)
    points, axes = _pose(utils, entities, joint)
    if angle is not None:
        still, own = axes[1 - index], axes[index]
        now = math.degrees(still.getAngle(own))
        want = angle if abs(now - angle) <= abs(180 - now - angle) else 180 - angle
        normal = still.cross(own)
        if normal.Length < 1e-9:  # parallel: any axis across will do
            helper = App.Vector(1, 0, 0) if abs(still.x) < 0.9 else App.Vector(0, 1, 0)
            normal = still.cross(helper)
        if abs(want - now) > 1e-9:
            _turn(parts, normal.normalize(), want - now, points[index])
        points, axes = _pose(utils, entities, joint)
    if distance is not None:
        offset = _offset(entities, points, axes)
        want = _target_distance(utils, key, entities, distance)
        if side:
            direction = axes[0] * side
        elif offset.Length > 1e-9:
            direction = App.Vector(offset).normalize()
        elif "plane" in [e.kind for e in entities]:
            direction = axes[[e.kind for e in entities].index("plane")]
        else:
            direction = axes[0].cross(App.Vector(1, 0, 0) if abs(axes[0].x) < 0.9
                                      else App.Vector(0, 1, 0)).normalize()
        shift = direction * want - offset
        _transform(parts, App.Placement(shift if index == 1 else shift * -1, App.Rotation()))


def measure(entities, key):
    """Current distance or angle between the entities, to start from."""
    _joints, utils = _modules()
    points, axes = _pose(utils, entities)
    if key == "angle":
        angle = math.degrees(axes[0].getAngle(axes[1]))
        return min(angle, 180 - angle)
    return max(_offset(entities, points, axes).Length - _radii(utils, entities), 0.0)


def _edge_shapes(utils, refs):
    """Edges in the assembly's coordinates."""
    shapes = []
    for ref in refs:
        obj = utils.getObject(ref)
        edge = obj.Shape.getElement(utils.getElementName(ref[1][0])).copy()
        edge.Placement = (utils.getGlobalPlacement(ref) * obj.Placement.inverse()
                          * edge.Placement)
        shapes.append(edge)
    return shapes


def _walk(edges):
    """Connected edges in order, each with the parameters where the path enters and leaves."""
    ordered = Part.sortEdges(edges)[0]
    result = []
    for i, edge in enumerate(ordered):
        ends = [edge.FirstParameter, edge.LastParameter]
        if result:
            last, _start, stop = result[-1]
            here = last.valueAt(stop)
            back = (edge.valueAt(ends[1]) - here).Length < (edge.valueAt(ends[0]) - here).Length
        elif len(ordered) > 1:
            touching = [v.Point for v in ordered[1].Vertexes]
            back = (min((edge.valueAt(ends[0]) - p).Length for p in touching)
                    < min((edge.valueAt(ends[1]) - p).Length for p in touching))
        else:
            back = False
        result.append((edge, *(ends[::-1] if back else ends)))
    return result


def _path_point(edges, percent):
    left = sum(e.Length for e in edges) * min(max(percent, 0.0), 100.0) / 100
    for edge, start, stop in _walk(edges):
        if left <= edge.Length + 1e-9:
            length = left if start < stop else edge.Length - left
            return edge.valueAt(edge.getParameterByLength(min(max(length, 0.0), edge.Length)))
        left -= edge.Length
    return edge.valueAt(stop)


def _nearest_percent(edges, point):
    total, done, best = sum(e.Length for e in edges), 0.0, None
    for edge, start, stop in _walk(edges):
        gap, pairs, _info = edge.distToShape(Part.Vertex(point))
        at = edge.Curve.parameter(pairs[0][0])
        low, high = edge.ParameterRange
        if at < low - 1e-9 and edge.Curve.isPeriodic():
            at += edge.Curve.period()
        length = edge.Curve.length(low, min(max(at, low), high))
        length = length if start < stop else edge.Length - length
        if best is None or gap < best[0]:
            best = gap, done + length
        done += edge.Length
    return best[1] / total * 100


def _set_offset(joint, offset):
    if not joint.Offset1.isSame(offset, 1e-9):
        joint.Offset1 = offset
    joint.Proxy.updateJCSPlacements(joint)


def _derived_offset(utils, joint):
    """Where width and path put the first connector, from the current geometry."""
    first = joint.Reference1
    base = _global(utils, first, joint.JointType == "Distance")
    refs = [[first[0], [name, name]] for name in joint.FeatureFlowRefs]
    if joint.FeatureFlowMate == "width":  # half way to the opposite face
        gap = _global(utils, refs[0], True).Base - base.Base
        return App.Placement(
            App.Vector(0, 0, gap.dot(base.Rotation.multVec(_Z)) / 2), App.Rotation())
    point = _path_point(_edge_shapes(utils, refs), joint.FeatureFlowValue)
    return base.inverse() * App.Placement(point, base.Rotation)


def _second_width_offset(utils, joint):
    base = _global(utils, joint.Reference2, True)
    name = joint.FeatureFlowRefs2[0]
    gap = _global(utils, [joint.Reference2[0], [name, name]], True).Base - base.Base
    return App.Placement(
        App.Vector(0, 0, gap.dot(base.Rotation.multVec(_Z)) / 2), App.Rotation())


def _refresh_offsets(utils, joint):
    mate = getattr(joint, "FeatureFlowMate", "")
    if mate == "width":
        offset = _second_width_offset(utils, joint)
        if not joint.Offset2.isSame(offset, 1e-9):
            joint.Offset2 = offset
    if mate in ("width", "path"):
        _set_offset(joint, _derived_offset(utils, joint))


def refresh(assembly):
    """Follow changed part sizes: width and path depend on measured geometry."""
    _joints, utils = _modules()
    stale = []
    for joint in _real_joints(assembly):
        if getattr(joint, "FeatureFlowMate", "") in ("width", "path"):
            try:
                old = joint.Offset1.copy(), joint.Offset2.copy()
                _refresh_offsets(utils, joint)
                if not (old[0].isSame(joint.Offset1, 1e-7)
                        and old[1].isSame(joint.Offset2, 1e-7)):
                    stale.append(joint)
            except Exception as err:  # a referenced face or edge is gone
                App.Console.PrintWarning(f"FeatureFlow: {joint.Label}: {err}\n")
    if stale:
        assembly.solve()
        assembly.recompute(True)
    return len(stale)


def _ask(key, start):
    unit, top = {"angle": (" (°)", 180.0), "path": (" (%)", 100.0)}.get(key, (" (mm)", 1e7))
    value, ok = QtWidgets.QInputDialog.getDouble(
        Gui.getMainWindow(), tr(TABLE[key][0]), tr(TABLE[key][0]) + unit,
        round(start, 4), 0.0, top, 3)
    return value if ok else None


def ask_value(entities, key):
    """Value for a new mate, starting from the present state; None when cancelled."""
    if key == "path":
        _joints, utils = _modules()
        edges, point = _path(entities)
        return _ask(key, _nearest_percent(
            _edge_shapes(utils, [e.ref for e in edges]), _global(utils, point.ref).Base))
    return _ask(key, measure(entities, key))


def _has_ground(assembly):
    return any(hasattr(j, "ObjectToGround") for j in _joint_list(assembly))


def _ground_first(utils, assembly):
    """As in SolidWorks, the first part stays fixed. Returns its label if newly fixed."""
    parts = utils.getMovablePartsWithin(assembly)
    if not parts or _has_ground(assembly):
        return ""
    joints, _utils = _modules()
    ground = utils.getJointGroup(assembly).newObject("App::FeaturePython", "GroundedJoint")
    joints.GroundedJoint(ground, parts[0])
    joints.ViewProviderGroundedJoint(ground.ViewObject)
    ground.recompute()
    return parts[0].Label


def _new_joint(assembly, key, joint_type, entities):
    joints, utils = _modules()
    joint = utils.getJointGroup(assembly).newObject("App::FeaturePython", "Joint")
    joints.Joint(joint, joints.JointTypes.index(joint_type))
    joints.ViewProviderJoint(joint.ViewObject)
    joint.Label = tr(TABLE[key][0])
    # Not setJointConnectors: it would first snap the parts onto each other.
    for number, entity in enumerate(entities):
        setattr(joint, f"Reference{number + 1}", entity.ref)
    joint.Visibility = False
    return joint


def _mark(joint, mate, **extra):
    """Extra properties for the mates FreeCAD does not know."""
    kinds = {str: "App::PropertyString", list: "App::PropertyStringList",
             float: "App::PropertyFloat"}
    for name, value in {"Mate": mate, **extra}.items():
        joint.addProperty(kinds[type(value)], "FeatureFlow" + name, "FeatureFlow")
        joint.setEditorMode("FeatureFlow" + name, 1)
        setattr(joint, "FeatureFlow" + name, value)


def _settle(utils, assembly, ground_later=False):
    """Solve and check; the label of a part fixed on the way is returned as second."""
    fixed = _ground_first(utils, assembly) if ground_later else ""
    return assembly.solve() == 0 and _all_satisfied(utils, assembly), fixed


def _place_distance(utils, assembly, joint, key, entities, value, ground_later):
    """FreeCAD's sign of a distance depends on the geometry; take the one that holds."""
    for sign in (1, -1) if value else (1,):
        joint.Distance = sign * (value or 0.0)
        joint.Proxy.updateJCSPlacements(joint)
        _move_into_place(utils, assembly, joint, key, entities, value)
        good, fixed = _settle(utils, assembly, ground_later)
        if good:
            break
    return good, fixed


def _side(utils, joint):
    points, axes = _pose(utils, _entities_of(utils, joint), joint)
    return (points[1] - points[0]).dot(axes[0])


def _place_symmetric(utils, assembly, pair, value, side):
    """Same distance from the plane on opposite sides, the second linked to the first."""
    entities = [_entities_of(utils, j) for j in pair]
    for one, two in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        pair[0].Distance = one * value
        pair[1].setExpression("Distance", f"{two} * {pair[0].Name}.Distance")
        pair[1].recompute()
        for joint, where, ents in zip(pair, (side, -side), entities):
            joint.Proxy.updateJCSPlacements(joint)
            _move_into_place(utils, assembly, joint, "symmetric", ents, value, where)
        good, _fixed = _settle(utils, assembly)
        if good and _side(utils, pair[0]) * side >= -1e-6 and _side(
                utils, pair[1]) * side <= 1e-6:
            return True
    return False


def _add_symmetric(utils, assembly, entities):
    plane, a, b = _mirror(entities)
    value = measure([plane, a], "distance")
    pair = [_new_joint(assembly, "symmetric", "Distance", [plane, e]) for e in (a, b)]
    for joint in pair:
        _mark(joint, "symmetric", Group=pair[0].Name)
        joint.Proxy.updateJCSPlacements(joint)
    side = 1 if _side(utils, pair[0]) >= 0 else -1
    return _place_symmetric(utils, assembly, pair, value, side)


def _add_width(utils, assembly, entities):
    (a1, a2), (b1, b2) = _width_pairs(entities)
    joint = _new_joint(assembly, "width", "Distance", [a1, b1])
    _mark(joint, "width", Refs=[a2.ref[1][0]], Refs2=[b2.ref[1][0]])
    _refresh_offsets(utils, joint)
    _move_into_place(utils, assembly, joint, "width", [a1, b1], 0.0)
    return _settle(utils, assembly)[0]


def _add_path(utils, assembly, entities, value):
    edges, point = _path(entities)
    joint = _new_joint(assembly, "path", "Ball", [edges[0], point])
    _mark(joint, "path", Refs=[e.ref[1][0] for e in edges], Value=float(value))
    _refresh_offsets(utils, joint)
    _move_into_place(utils, assembly, joint, "path", _entities_of(utils, joint), 0.0)
    return _settle(utils, assembly)[0]


def _add_simple(utils, assembly, key, entities, value, ground_later):
    kinds = [e.kind for e in entities]
    joint_type = {
        "coincident": "Distance", "tangent": "Distance", "distance": "Distance",
        "concentric": "Ball" if kinds == ["sphere", "sphere"] else "Cylindrical",
        "parallel": "Perpendicular" if _swapped(kinds) else "Parallel",
        "perpendicular": "Parallel" if _swapped(kinds) else "Perpendicular",
        "lock": "Fixed", "angle": "Angle",
    }[key]
    joint = _new_joint(assembly, key, joint_type, entities)
    if joint_type == "Distance":
        return _place_distance(utils, assembly, joint, key, entities, value, ground_later)
    if joint_type == "Angle":
        joint.Angle = value
    elif key == "lock":
        a, b = (_global(utils, e.ref) for e in entities)
        joint.Offset2 = b.inverse() * a
    joint.Proxy.updateJCSPlacements(joint)
    if key != "lock":
        _move_into_place(utils, assembly, joint, key, entities, value)
    return _settle(utils, assembly, ground_later)


def _undoable(assembly, title, action):
    """Run action() as one undo step; take everything back unless it returns True."""
    _joints, utils = _modules()
    before = {p: p.Placement.copy() for p in utils.getMovablePartsWithin(assembly)}
    App.setActiveTransaction(title)
    try:
        good = action()
    except Exception as err:
        App.Console.PrintError(f"FeatureFlow: {err}\n")
        good = False
    if good:
        assembly.recompute(True)
        App.closeActiveTransaction()
    else:
        App.closeActiveTransaction(True)
        for part, placement in before.items():
            part.Placement = placement
    return good


def apply(assembly, key, entities, value=None, title=None):
    """Add the mate as one undo step. Returns a message or ''."""
    if key not in applicable(assembly, entities):
        return tr("This mate does not fit the selection.")
    if key in ("distance", "angle", "path") and value is None:
        value = ask_value(entities, key)
        if value is None:
            return ""
    _joints, utils = _modules()
    movable = utils.getMovablePartsWithin(assembly)
    # The first part may still be aligned to the assembly's own planes before it is fixed.
    later = len(entities) == 2 and any(e.ref[0] not in movable for e in entities)
    fixed = []

    def add():
        if not later:
            fixed.append(_ground_first(utils, assembly))
        if key == "symmetric":
            return _add_symmetric(utils, assembly, entities)
        if key == "width":
            return _add_width(utils, assembly, entities)
        if key == "path":
            return _add_path(utils, assembly, entities, value)
        good, label = _add_simple(utils, assembly, key, entities, value, later)
        fixed.append(label)
        return good

    if not _undoable(assembly, title or tr(TABLE[key][0]), add):
        return tr("Not added: it conflicts with the existing mates.")
    label = "".join(fixed)
    return tr("Fixed as the first part:") + " " + label if label else ""


EDITABLE = ("distance", "angle", "symmetric", "path")


def edit(assembly, name, value=None):
    """Change the value of a mate."""
    _joints, utils = _modules()
    joint = assembly.Document.getObject(name)
    key = _name(utils, joint)
    if value is None:
        value = _ask(key, joint.FeatureFlowValue if key == "path" else _value(joint))
        if value is None:
            return ""
    entities = _entities_of(utils, joint)

    def change():
        if key == "symmetric":
            side = 1 if _side(utils, joint) >= 0 else -1
            return _place_symmetric(utils, assembly, _group(assembly, joint), value, side)
        if key == "distance":
            return _place_distance(utils, assembly, joint, key, entities, value, False)[0]
        if key == "path":
            joint.FeatureFlowValue = value
            _refresh_offsets(utils, joint)
        else:
            joint.Angle = value
        _move_into_place(utils, assembly, joint, key, entities, value)
        return _settle(utils, assembly)[0]

    if not _undoable(assembly, tr(TABLE[key][0]), change):
        return tr("Not changed: it conflicts with the other mates.")
    return ""


def flip(assembly, name):
    """Mate alignment: turn the part around."""
    _joints, utils = _modules()
    joint = assembly.Document.getObject(name)
    entities = _entities_of(utils, joint)

    def turn():
        index, parts = _moving_group(assembly, joint, entities)
        if index is None:
            return False
        points, axes = _pose(utils, entities, joint)
        across = axes[index].cross(
            App.Vector(1, 0, 0) if abs(axes[index].x) < 0.9 else App.Vector(0, 1, 0))
        _turn(parts, across.normalize(), 180, points[index])
        turned = _pose(utils, entities, joint)[1][index]
        return (_settle(utils, assembly)[0]
                and _pose(utils, entities, joint)[1][index].dot(turned) > 0)

    if not _undoable(assembly, tr("Flip alignment"), turn):
        return tr("Other mates prevent flipping.")
    return ""


def remove(assembly, name):
    joint = assembly.Document.getObject(name)

    def delete():
        for each in reversed(_group(assembly, joint)):
            assembly.Document.removeObject(each.Name)
        return True

    _undoable(assembly, tr("Delete mate"), delete)
    return ""
