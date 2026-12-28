# SPDX-License-Identifier: LGPL-2.1-or-later
"""Sketch relations by SolidWorks' rules, stored as normal FreeCAD constraints.

Given the selected entities, applicable() lists only the relations that make
sense for them, and apply() refuses one that would over-define the sketch.
"""
from collections import namedtuple

import FreeCADGui as Gui
import Sketcher

from .catalog import N, tr

# pos 0 is the whole curve; 1 start, 2 end, 3 center. kind: point/line/arc/circle/curve
Entity = namedtuple("Entity", "geo pos kind")

TABLE = {  # key: (label, icon)
    "horizontal": (N("Horizontal"), "Constraint_Horizontal"),
    "vertical": (N("Vertical"), "Constraint_Vertical"),
    "collinear": (N("Collinear"), "Constraint_Tangent"),
    "parallel": (N("Parallel"), "Constraint_Parallel"),
    "perpendicular": (N("Perpendicular"), "Constraint_Perpendicular"),
    "tangent": (N("Tangent"), "Constraint_Tangent"),
    "concentric": (N("Concentric"), "Constraint_Concentric"),
    "coradial": (N("Coradial"), "Constraint_EqualLength"),
    "midpoint": (N("Midpoint"), "Constraint_Symmetric"),
    "coincident": (N("Coincident"), "Constraint_PointOnPoint"),
    "equal": (N("Equal"), "Constraint_EqualLength"),
    "symmetric": (N("Symmetric"), "Constraint_Symmetric"),
    "fix": (N("Fix"), "Constraint_Block"),
}
ROUND = ("circle", "arc")
_TYPE_NAMES = {
    "Horizontal": "horizontal", "Vertical": "vertical", "Parallel": "parallel",
    "Perpendicular": "perpendicular", "Tangent": "tangent", "Coincident": "coincident",
    "PointOnObject": "coincident", "Equal": "equal", "Symmetric": "symmetric", "Block": "fix",
}


def geometry(sketch, geo):
    return sketch.Geometry[geo] if geo >= 0 else sketch.ExternalGeo[-geo - 1]


def _kind(sketch, geo):
    name = geometry(sketch, geo).TypeId
    return {"Part::GeomLineSegment": "line", "Part::GeomCircle": "circle",
            "Part::GeomArcOfCircle": "arc", "Part::GeomPoint": "point"}.get(name, "curve")


def entity(sketch, geo, pos):
    return Entity(geo, pos, "point") if pos else Entity(geo, 0, _kind(sketch, geo))


def selected(sketch):
    """Selected sketch entities; None if something else is selected too."""
    found = []
    for item in Gui.Selection.getSelectionEx("", 0):
        for path in item.SubElementNames:
            name = path.split(".")[-1]
            digits = "".join(c for c in name if c.isdigit())
            if name == "RootPoint":
                entity = Entity(-1, 1, "point")
            elif name == "H_Axis":
                entity = Entity(-1, 0, "line")
            elif name == "V_Axis":
                entity = Entity(-2, 0, "line")
            elif name.startswith("Vertex") and digits:
                geo, pos = sketch.getGeoVertexIndex(int(digits) - 1)
                entity = Entity(geo, pos, "point")
            elif name.startswith(("Edge", "ExternalEdge")) and digits:
                geo = int(digits) - 1 if name.startswith("Edge") else -int(digits) - 2
                kind = _kind(sketch, geo)
                entity = Entity(geo, 1 if kind == "point" else 0, kind)
            else:
                return None
            if entity not in found:
                found.append(entity)
    return found


def _split(entities):
    points = [e for e in entities if e.kind == "point"]
    return points, [e for e in entities if e.kind != "point"]


def _axis_and_pair(sketch, entities):
    """For Symmetric: the mirror line and the two entities, or None."""
    points, curves = _split(entities)
    if len(points) == 2 and len(curves) == 1 and curves[0].kind == "line":
        return curves[0], points
    if points or len(curves) != 3:
        return None
    lines = [e for e in curves if e.kind == "line"]
    if len(lines) == 1:
        axis = lines[0]
    else:  # as in SolidWorks, a centerline or an axis marks the mirror line
        axes = [e for e in lines if e.geo in (-1, -2)
                or (e.geo >= 0 and sketch.getConstruction(e.geo))]
        if len(axes) != 1:
            return None
        axis = axes[0]
    pair = [e for e in curves if e != axis]
    if pair[0].kind != pair[1].kind or pair[0].kind not in ("line", "circle"):
        return None
    return axis, pair


def applicable(sketch, entities):
    """Relation keys that fit the selection, in display order."""
    if not entities or all(e.geo < 0 for e in entities):
        return []
    points, curves = _split(entities)
    np, nc = len(points), len(curves)
    lines = [e for e in curves if e.kind == "line"]
    rounds = [e for e in curves if e.kind in ROUND]
    keys = set()
    if not np and nc == len(lines) and all(e.geo >= 0 for e in lines):
        keys |= {"horizontal", "vertical"}
    if not nc and np >= 2:
        keys |= {"horizontal", "vertical"}
    if not np and nc == len(lines) and nc >= 2:
        keys |= {"collinear", "parallel", "equal"}
        if nc == 2:
            keys.add("perpendicular")
        if any(e.geo in (-1, -2) for e in lines):
            keys.discard("equal")  # the axes have no length
    if not np and nc == 2 and len(lines) < 2:
        keys.add("tangent")
    if not np and nc >= 2 and nc == len(rounds):
        keys |= {"concentric", "coradial", "equal"}
    if np == 1 and nc == 1:
        keys.add("coincident")
        if curves[0].kind == "line" and curves[0].geo not in (-1, -2):
            keys.add("midpoint")
        if curves[0].kind in ROUND:
            keys.add("concentric")
    if np >= 2 and not nc:
        keys.add("coincident")
    if _axis_and_pair(sketch, entities):
        keys.add("symmetric")
    if all(e.geo >= 0 for e in entities):
        keys.add("fix")
    return [k for k in TABLE if k in keys]


def _symmetric(sketch, entities):
    axis, (a, b) = _axis_and_pair(sketch, entities)
    make = Sketcher.Constraint
    if a.kind == "point":
        return [make("Symmetric", a.geo, a.pos, b.geo, b.pos, axis.geo)]
    if a.kind == "circle":
        return [make("Symmetric", a.geo, 3, b.geo, 3, axis.geo), make("Equal", a.geo, b.geo)]
    # Two lines: pair the end points that already lie closest to their mirror image.
    mirror, first, second = (geometry(sketch, e.geo) for e in (axis, a, b))
    base = mirror.StartPoint
    direction = (mirror.EndPoint - base).normalize()

    def image(p):
        foot = base + direction * (p - base).dot(direction)
        return foot * 2 - p

    start, end = image(first.StartPoint), image(first.EndPoint)
    straight = (start - second.StartPoint).Length + (end - second.EndPoint).Length
    crossed = (start - second.EndPoint).Length + (end - second.StartPoint).Length
    ends = (1, 2) if straight <= crossed else (2, 1)
    return [make("Symmetric", a.geo, i + 1, b.geo, ends[i], axis.geo) for i in (0, 1)]


def _tangent(sketch, a, b):
    """Tangent at a shared end point replaces the coincidence there, as FreeCAD wants."""
    for index, c in enumerate(sketch.Constraints):
        if (c.Type == "Coincident" and {c.First, c.Second} == {a.geo, b.geo}
                and c.FirstPos in (1, 2) and c.SecondPos in (1, 2)):
            return [index], [Sketcher.Constraint(
                "Tangent", c.First, c.FirstPos, c.Second, c.SecondPos)]
    return [], [Sketcher.Constraint("Tangent", a.geo, b.geo)]


def _build(sketch, key, entities):
    """Return (constraint indices to replace, new constraints)."""
    make = Sketcher.Constraint
    points, curves = _split(entities)
    # Chain to an internal entity first: FreeCAD allows one external partner each.
    curves.sort(key=lambda e: e.geo < 0)
    points.sort(key=lambda e: e.geo < 0)
    if key in ("horizontal", "vertical"):
        name = key.capitalize()
        if curves:
            return [], [make(name, e.geo) for e in curves]
        a = points[0]
        return [], [make(name, a.geo, a.pos, b.geo, b.pos) for b in points[1:]]
    if key == "coincident":
        a = points[0]
        if curves:
            return [], [make("PointOnObject", a.geo, a.pos, curves[0].geo)]
        return [], [make("Coincident", a.geo, a.pos, b.geo, b.pos) for b in points[1:]]
    if key == "midpoint":
        line, p = curves[0].geo, points[0]
        return [], [make("Symmetric", line, 1, line, 2, p.geo, p.pos)]
    if key == "symmetric":
        return [], _symmetric(sketch, entities)
    if key == "fix":
        new = [make("Block", e.geo) for e in curves]
        for p in points:
            at = sketch.getPoint(p.geo, p.pos)
            new += [make("DistanceX", p.geo, p.pos, at.x), make("DistanceY", p.geo, p.pos, at.y)]
        return [], new
    if key == "tangent":
        return _tangent(sketch, *curves)
    a = curves[0]
    if key in ("concentric", "coradial"):
        others = [(e.geo, 3) for e in curves[1:]] + [(p.geo, p.pos) for p in points]
        new = [make("Coincident", a.geo, 3, geo, pos) for geo, pos in others]
        if key == "coradial":
            new += [make("Equal", a.geo, e.geo) for e in curves[1:]]
        return [], new
    name = {"collinear": "Tangent", "parallel": "Parallel",
            "perpendicular": "Perpendicular", "equal": "Equal"}[key]
    return [], [make(name, a.geo, e.geo) for e in curves[1:]]


def _collapsed(sketch):
    """Curves without size. The solver may shrink one instead of reporting a conflict."""
    return {i for i, g in enumerate(sketch.Geometry)
            if g.TypeId != "Part::GeomPoint" and hasattr(g, "length") and g.length() < 1e-6}


def _change(sketch, title, drop, new):
    """Edit the constraints as one undo step. Returns an error text or ''."""
    doc = sketch.Document
    before, shapes = sketch.Constraints, sketch.Geometry
    was_solved, small = sketch.solve() == 0, _collapsed(sketch)
    doc.openTransaction(title)
    error = ""
    try:
        for index in sorted(drop, reverse=True):
            sketch.delConstraint(index)
        if new:
            sketch.addConstraint(new)
        if was_solved and new and (sketch.solve() != 0 or _collapsed(sketch) - small):
            error = tr("Not added: the sketch would be over-defined.")
    except Exception as err:  # FreeCAD rejects the combination
        error = str(err)
    if error:
        sketch.Constraints = []
        sketch.Geometry = shapes
        sketch.Constraints = before
        sketch.solve()
    doc.commitTransaction()
    if not error:
        doc.recompute()
    return error


def apply(sketch, key, entities):
    if key not in applicable(sketch, entities):
        return tr("This relation does not fit the selection.")
    drop, new = _build(sketch, key, entities)
    return _change(sketch, tr(TABLE[key][0]), drop, new)


def _name(sketch, c):
    key = _TYPE_NAMES[c.Type]
    if c.Type == "Coincident" and c.FirstPos == 3 and c.SecondPos == 3:
        return "concentric"
    if c.Type == "Symmetric" and c.First == c.Second and c.ThirdPos:
        return "midpoint"
    if (c.Type == "Tangent" and not c.FirstPos and c.Second > -2000
            and _kind(sketch, c.First) == _kind(sketch, c.Second) == "line"):
        return "collinear"
    return key


def existing(sketch, entities):
    """Relations of the selection as [(constraint index, relation key)].

    With several entities, only relations between them, as in SolidWorks.
    """
    result = []
    for index, c in enumerate(sketch.Constraints):
        if c.Type not in _TYPE_NAMES:
            continue  # dimensions are not relations
        ends = [(c.First, c.FirstPos), (c.Second, c.SecondPos), (c.Third, c.ThirdPos)]
        hits = sum(
            any(geo == e.geo and (e.kind != "point" or pos == e.pos) for geo, pos in ends)
            for e in entities)
        if hits >= min(2, len(entities)) and hits:
            result.append((index, _name(sketch, c)))
    return result


def remove(sketch, index):
    return _change(sketch, tr("Delete relation"), [index], [])
