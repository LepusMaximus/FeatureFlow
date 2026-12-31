# SPDX-License-Identifier: LGPL-2.1-or-later
"""Dimensions on a drawing: by selection, and taken over from the model.

Same interface as relations.py: selected, applicable, existing, apply, remove.

FreeCAD's drawing dimensions remember only "Edge4" or "Vertex2" of a view, and those
numbers may belong to another edge after a change of the model. Each dimension made here
therefore also stores which points of the model's sketches it belongs to, and refresh()
finds them again. A dimension whose geometry is gone turns red.
"""
import json
import math
import time
from collections import namedtuple

import FreeCAD as App
import FreeCADGui as Gui

from . import centers, drawing, drawlayout, drawtool, standard
from .catalog import N, tr

V = App.Vector
Entity = namedtuple("Entity", "view name kind")

TITLE = N("Existing dimensions")
TABLE = {  # key: (label, icon)
    "length": (N("Length"), "TechDraw_LengthDimension"),
    "distance": (N("Distance"), "TechDraw_LengthDimension"),
    "horizontal": (N("Horizontal"), "TechDraw_HorizontalDimension"),
    "vertical": (N("Vertical"), "TechDraw_VerticalDimension"),
    "diameter": (N("Diameter"), "TechDraw_DiameterDimension"),
    "radius": (N("Radius"), "TechDraw_RadiusDimension"),
    "angle": (N("Angle"), "TechDraw_AngleDimension"),
    "angle3": (N("Angle"), "TechDraw_AngleDimension"),
    "ordinate": (N("Ordinate Dimensions"), "TechDraw_ExtensionCreateHorizCoordDimension"),
    "baseline": (N("Dimensions from Here"), "TechDraw_ExtensionCreateVertCoordDimension"),
}
_TOOLS = ("ordinate", "baseline")  # start drawtool.py with the selection
_TYPES = {"length": "Distance", "distance": "Distance", "horizontal": "DistanceX",
          "vertical": "DistanceY", "diameter": "Diameter", "radius": "Radius",
          "angle": "Angle", "angle3": "Angle3Pt"}
_KEYS = {"Distance": "distance", "DistanceX": "horizontal", "DistanceY": "vertical",
         "Diameter": "diameter", "Radius": "radius", "Angle": "angle", "Angle3Pt": "angle3"}
_DATA = "FeatureFlowGeometry"
_LOST = (0.85, 0.1, 0.1, 0.0)
_EPS = 2e-3
_NEAR, _STEP = drawlayout.NEAR, drawlayout.STEP  # rows of dimensions beside a view, in mm on the sheet


def near(a, b):
    return abs(a[0] - b[0]) < _EPS and abs(a[1] - b[1]) < _EPS


# --- where the points of a view come from ---------------------------------------
class Model:
    """Sketch points and feature sizes of the body that a view shows.

    An anchor names a point: [sketch, geometry, position, feature, side]. With a feature,
    the point is moved along the sketch normal by the feature's length: side is 1 or -1,
    or 2 or -2 for half of it.
    """

    def __init__(self, view):
        self.bodies = []
        for source in view.Source:
            if source.isDerivedFrom("PartDesign::Body"):
                self.bodies.append((source, source.Placement))
            elif source.TypeId == "App::Part":
                self.bodies += [(o, source.Placement * o.Placement) for o in source.Group
                                if o.isDerivedFrom("PartDesign::Body")]
        self.doc = view.Document
        self.sketches = {}  # name: (sketch, placement on the drawing, [feature, ...])
        self.features = []
        for body, placement in self.bodies:
            for feature in body.Group:
                if getattr(feature, "Suppressed", False) or feature.Document != self.doc:
                    continue
                self.features.append(feature)
                profile = getattr(feature, "Profile", None)
                sketch = profile[0] if profile else None
                if sketch is None or not sketch.isDerivedFrom("Sketcher::SketchObject"):
                    continue
                entry = self.sketches.setdefault(
                    sketch.Name, (sketch, placement * sketch.Placement, []))
                entry[2].append(feature)

    @staticmethod
    def length(feature):
        """Length of a feature with a fixed depth, else 0."""
        if (feature.TypeId in ("PartDesign::Pad", "PartDesign::Pocket")
                and str(feature.Type) == "Length"):
            return feature.Length.Value
        return 0

    def point(self, anchor):
        name, geo, pos, feature, side = anchor
        sketch, placement, _features = self.sketches[name]
        point = V(sketch.getPoint(geo, pos))
        if feature:
            length = self.length(self.doc.getObject(feature))
            point.z += length * (side if abs(side) == 1 else side / 4)
        return placement.multVec(point)

    def anchors(self):
        """All anchors with their points, those in a sketch plane first."""
        flat, raised = [], []
        for name, (sketch, _placement, features) in self.sketches.items():
            spots = [(-1, 1)]
            for geo, shape in enumerate(sketch.Geometry):
                if sketch.getConstruction(geo):
                    continue
                spots += [(geo, pos) for pos in {
                    "Part::GeomLineSegment": (1, 2), "Part::GeomCircle": (3,),
                    "Part::GeomArcOfCircle": (1, 2, 3), "Part::GeomPoint": (1,)}.get(
                        shape.TypeId, ())]
            for geo, pos in spots:
                flat.append([name, geo, pos, "", 0])
                for feature in features:
                    if self.length(feature):
                        raised += [[name, geo, pos, feature.Name, s] for s in (1, -1, 2, -2)]
        return [(a, self.point(a)) for a in flat + raised]

    def round_radius(self, anchor, feature=""):
        """Radius of the sketch circle around an anchor, or of the hole made there."""
        if feature:
            return self.doc.getObject(feature).Diameter.Value / 2
        return self.sketches[anchor[0]][0].Geometry[anchor[1]].Radius


class Sight:
    """What a view shows, in model size with y upward, and how the model maps to it."""

    def __init__(self, view):
        self.view = view
        self.points, self.edges = [], []
        index = 0
        while True:
            try:
                point = view.getVertexByIndex(index).Point
            except ValueError:  # past the last one
                break
            self.points.append((f"Vertex{index}", (point.x, point.y)))
            index += 1
        index = 0
        while True:
            try:
                self.edges.append((f"Edge{index}", view.getEdgeByIndex(index)))
            except ValueError:
                break
            index += 1
        self.names = dict(self.points)
        self.by_edge = dict(self.edges)
        own = centers.own_lines(view)  # they stick out of the part
        boxes = [edge.BoundBox for name, edge in self.edges
                 if not (own and self._is_one_of(name, own))]
        self.half = (max((max(abs(b.XMin), abs(b.XMax)) for b in boxes), default=0),
                     max((max(abs(b.YMin), abs(b.YMax)) for b in boxes), default=0))
        self.model = Model(view)
        self.center = self._find_center()
        self._anchors = None

    def _is_one_of(self, name, lines):
        if self.by_edge[name].Curve.TypeId != "Part::GeomLine":
            return False
        a, b = self.ends(name)
        return any((near(a, line[:2]) and near(b, line[2:]))
                   or (near(b, line[:2]) and near(a, line[2:])) for line in lines)

    def _find_center(self):
        """The projected model point at the origin of the view's geometry.

        FreeCAD's own answer is a little off for round shapes, so it is corrected by the
        vertices: the shift that most of them agree on.
        """
        center = self.view.projectPoint(self.view.getGeometricCenter())
        if not self.model.sketches:
            return center
        corners = []
        for body, placement in self.model.bodies:
            move = placement * body.Placement.inverse()
            for vertex in body.Shape.Vertexes:
                p = self.view.projectPoint(move.multVec(vertex.Point)) - center
                corners.append((p.x, p.y))
        near = max(self.half) * .03 + _EPS
        votes = {}
        for _name, (x, y) in self.points[:200]:
            for px, py in corners:
                if abs(px - x) < near and abs(py - y) < near:
                    shift = (round((px - x) * 2000), round((py - y) * 2000))
                    votes.setdefault(shift, []).append((px - x, py - y))
        if not votes:
            return center
        best = max(votes.values(), key=len)[0]
        return center + V(best[0], best[1], 0)

    def project(self, point):
        p = self.view.projectPoint(point) - self.center
        return p.x, p.y

    def vertex(self, at):
        for name, point in self.points:
            if near(point, at):
                return name
        return None

    def ends(self, name):
        """End points of a straight edge."""
        return [(v.Point.x, v.Point.y) for v in self.by_edge[name].Vertexes]

    def line(self, a, b):
        for name, edge in self.edges:
            if edge.Curve.TypeId == "Part::GeomLine":
                p, q = self.ends(name)
                if (near(p, a) and near(q, b)) or (near(p, b) and near(q, a)):
                    return name
        return None

    def rounds(self):
        for name, edge in self.edges:
            if edge.Curve.TypeId == "Part::GeomCircle":
                center = edge.Curve.Center
                yield name, (center.x, center.y), edge.Curve.Radius

    def anchor(self, at):
        if self._anchors is None:
            self._anchors = [(a, self.project(p)) for a, p in self.model.anchors()]
        for anchor, point in self._anchors:
            if near(point, at):
                return anchor
        return None

    # A reference is ["point", anchor], ["line", anchor, anchor],
    # ["round", anchor, hole or ""] or ["fillet", feature].
    def describe(self, name):
        """The reference for an edge or vertex; None if the model does not explain it."""
        if name in self.names:
            anchor = self.anchor(self.names[name])
            return ["point", anchor] if anchor else None
        edge = self.by_edge.get(name)
        if edge is None:
            return None
        if edge.Curve.TypeId == "Part::GeomLine":
            anchors = [self.anchor(p) for p in self.ends(name)]
            return ["line"] + anchors if len(anchors) == 2 and all(anchors) else None
        for known, center, radius in self.rounds():
            if known != name:
                continue
            for anchor, point in self._all_centers():
                if not near(point, center):
                    continue
                if abs(self.model.round_radius(anchor) - radius) < _EPS:
                    return ["round", anchor, ""]
                for feature in self.model.sketches[anchor[0]][2]:
                    if (feature.TypeId == "PartDesign::Hole"
                            and abs(feature.Diameter.Value / 2 - radius) < _EPS):
                        return ["round", anchor, feature.Name]
            for feature in self.model.features:
                if (feature.TypeId == "PartDesign::Fillet"
                        and abs(feature.Radius.Value - radius) < _EPS):
                    return ["fillet", feature.Name]
        return None

    def _all_centers(self):
        self.anchor((1e9, 1e9))  # fills the list
        return [(a, p) for a, p in self._anchors if a[2] == 3 and not a[3]]

    def find(self, reference):
        """Name of the edge or vertex that a reference means now, or None."""
        kind = reference[0]
        try:
            if kind == "fillet":
                wanted = self.model.doc.getObject(reference[1]).Radius.Value
                return next((n for n, _c, r in self.rounds() if abs(r - wanted) < _EPS), None)
            at = self.project(self.model.point(reference[1]))
            if kind == "point":
                return self.vertex(at)
            if kind == "line":
                return self.line(at, self.project(self.model.point(reference[2])))
            wanted = self.model.round_radius(reference[1], reference[2])
            return next((n for n, c, r in self.rounds()
                         if near(c, at) and abs(r - wanted) < _EPS), None)
        except (AttributeError, IndexError, KeyError, ValueError):  # deleted in the model
            return None


# --- dimension objects ------------------------------------------------------------
def dimensions(page):
    return [v for v in page.Views if v.isDerivedFrom("TechDraw::DrawViewDimension")]


def _of(page, view):
    return [d for d in dimensions(page) if _references(d)[0] == view]


def _references(dim):
    """(view, [names]) of a dimension; (None, []) if it uses several views or none."""
    pairs = [(view, name) for view, names in dim.References2D
             for name in ((names,) if isinstance(names, str) else names)]
    if not pairs or any(view != pairs[0][0] for view, _name in pairs):
        return None, []
    return pairs[0][0], [name for _view, name in pairs]


def _data(dim):
    text = getattr(dim, _DATA, "")
    return json.loads(text) if text else None


def plain(view):
    """Sections, details and turned views have coordinates of their own."""
    return (view.TypeId in ("TechDraw::DrawViewPart", "TechDraw::DrawProjGroupItem")
            and abs(view.Rotation.Value) < 1e-6)


def _remember(dim, sight, names):
    """Store what the dimension belongs to. False if the model does not explain it."""
    if not plain(sight.view):
        return False
    references = [sight.describe(name) for name in names]
    if not references or None in references:
        return False
    if _DATA not in dim.PropertiesList:
        dim.addProperty("App::PropertyString", _DATA, "FeatureFlow", "", 4)
    scale = sight.view.getScale()
    data = {"refs": references, "half": [h * scale for h in sight.half]}
    if dim.Type in ("Diameter", "Radius"):
        data["center"] = _center(sight, names[0])
    setattr(dim, _DATA, json.dumps(data))
    return True


def _center(sight, name):
    """Center of a circle on the sheet, relative to the view."""
    scale = sight.view.getScale()
    return next(([c[0] * scale, c[1] * scale] for n, c, _r in sight.rounds() if n == name), None)


def _level(dim, vertical):
    return dim.X.Value if vertical else dim.Y.Value


def _place(dim, sight, points, others):
    """Beside the view, nearest free row; on the side where the measured points are."""
    scale = sight.view.getScale()
    (ax, ay), (bx, by) = [(x * scale, y * scale) for x, y in points]
    half = [h * scale for h in sight.half]
    if dim.Type in ("Diameter", "Radius"):
        reach = math.hypot(bx - ax, by - ay)
        for turn in (45, 135, -45, -135, 20, 160):
            x = ax + (reach + 9) * math.cos(math.radians(turn))
            y = ay + (reach + 9) * math.sin(math.radians(turn))
            if all(math.hypot(o.X.Value - x, o.Y.Value - y) > 12 for o in others):
                break
        dim.X, dim.Y = x, y
        return
    level = dim.Type == "DistanceX" or (dim.Type == "Distance" and abs(ay - by) < .01)
    upright = dim.Type == "DistanceY" or (dim.Type == "Distance" and abs(ax - bx) < .01)
    if not level and not upright:
        length = math.hypot(bx - ax, by - ay) or 1
        nx, ny = (by - ay) / length, (ax - bx) / length
        mx, my = (ax + bx) / 2, (ay + by) / 2
        side = 1 if nx * mx + ny * my >= 0 else -1
        dim.X, dim.Y = mx + side * _NEAR * nx, my + side * _NEAR * ny
        return
    low, high, across, edge = ((min(ax, bx), max(ax, bx), ay + by, half[1]) if level
                               else (min(ay, by), max(ay, by), ax + bx, half[0]))
    side = 1 if across >= -.01 else -1
    middle, reach = (low + high) / 2, max(high - low, 12) / 2 + 1
    row = 0
    while True:
        place = side * (edge + _NEAR + _STEP * row)
        if not any(abs(_level(o, upright) - place) < _STEP * .9
                   and abs((o.Y.Value if upright else o.X.Value) - middle)
                   < reach + _reach(o, scale) for o in others):
            break
        row += 1
    dim.X, dim.Y = (middle, place) if level else (place, middle)


def _reach(dim, scale):
    if dim.Type not in ("Distance", "DistanceX", "DistanceY"):
        return 6
    return max(dim.getRawValue() * scale, 12) / 2


def _add(sight, type_name, names, points, zero=False):
    page, doc = sight.view.findParentPage(), sight.view.Document
    others = [d for d in dimensions(page) if _references(d)[0] == sight.view]
    dim = doc.addObject("TechDraw::DrawViewDimension", "Dimension")
    dim.Type = type_name
    dim.MeasureType = "Projected"
    standard.style(dim, page)
    if zero:  # the start of ordinate dimensions
        dim.Arbitrary, dim.FormatSpec = True, "0"
    dim.References2D = [(sight.view, name) for name in names]
    page.addView(dim)
    _place(dim, sight, points, others)
    drawlayout.keep_auto(dim)
    _remember(dim, sight, names)
    dim.recompute()
    sight.view.Label = sight.view.Label  # shows the dimension below its view in the tree
    return dim


# --- by selection -------------------------------------------------------------------
def selected(page):
    """Selected edges and vertices of one view; None if something else is selected."""
    found = []
    for item in Gui.Selection.getSelectionEx("", 0):
        view = item.Object
        if not view.isDerivedFrom("TechDraw::DrawViewPart") or not item.SubElementNames:
            return None
        for name in item.SubElementNames:
            if found and found[0].view != view.Name:
                return None
            if name.startswith("Vertex"):
                kind = "point"
            elif name.startswith("Edge"):
                try:
                    edge = view.getEdgeBySelection(name)
                except ValueError:
                    return None
                kind = {"Part::GeomLine": "line", "Part::GeomCircle": "circle"}.get(
                    edge.Curve.TypeId, "curve")
                if kind == "circle" and len(edge.Vertexes) > 1:
                    kind = "arc"
            else:
                return None
            entity = Entity(view.Name, name, kind)
            if entity not in found:
                found.append(entity)
    return found


def _sight(page, entities):
    return Sight(page.Document.getObject(entities[0].view))


def _spot(sight, entity):
    """The point an entity is measured from: a vertex, or the center of a circle."""
    if entity.kind == "point":
        return sight.names.get(entity.name)
    return next((c for n, c, _r in sight.rounds() if n == entity.name), None)


def _direction(sight, entity):
    (ax, ay), (bx, by) = sight.ends(entity.name)
    length = math.hypot(bx - ax, by - ay)
    return (bx - ax) / length, (by - ay) / length


def _span(sight, entities):
    """Two points for a length: the ends of a line, or two points or centers."""
    if len(entities) == 1 and entities[0].kind == "line":
        return sight.ends(entities[0].name)
    if len(entities) == 2 and all(e.kind in ("point", "circle", "arc") for e in entities):
        return [_spot(sight, e) for e in entities]
    return None


def applicable(page, entities):
    keys = _fitting(page, entities)
    if entities and len(entities) == 1 and drawtool.can_start(_sight(page, entities), entities[0]):
        keys = [*keys, *_TOOLS]
    return keys


def _fitting(page, entities):
    if not entities or len(entities) > 3:
        return []
    sight = _sight(page, entities)
    kinds = [e.kind for e in entities]
    if kinds == ["circle"]:
        return ["diameter", "radius"]
    if kinds == ["arc"]:
        return ["radius", "diameter"]
    if kinds == ["point"] * 3:
        return ["angle3"]
    span = _span(sight, entities)
    if span and None not in span:
        dx, dy = abs(span[0][0] - span[1][0]), abs(span[0][1] - span[1][1])
        first = "length" if len(entities) == 1 else "distance"
        if dx < _EPS and dy < _EPS:
            return []
        return [first] if dx < _EPS or dy < _EPS else [first, "horizontal", "vertical"]
    if kinds == ["line", "line"]:
        a, b = (_direction(sight, e) for e in entities)
        if abs(a[0] * b[1] - a[1] * b[0]) > 1e-6:
            return ["angle"]
        (px, py), (qx, qy) = sight.ends(entities[0].name)[0], sight.ends(entities[1].name)[0]
        return ["distance"] if abs((qx - px) * a[1] - (qy - py) * a[0]) > _EPS else []
    if len(kinds) == 2 and "line" in kinds and "curve" not in kinds:
        return ["distance"]
    return []


def apply(page, key, entities):
    """Create the dimension. Returns a message if that is not possible."""
    if key not in applicable(page, entities):
        return tr("This dimension does not fit the selection.")
    if key in _TOOLS:
        from . import controller

        controller.instance().tool.start(key, entities)
        return ""
    sight = _sight(page, entities)
    names, points = [e.name for e in entities], None
    if key in ("diameter", "radius"):
        center, radius = next((c, r) for n, c, r in sight.rounds() if n == names[0])
        points = (center, (center[0] + radius, center[1]))
    elif key in ("angle", "angle3"):
        ends = [p for e in entities for p in
                (sight.ends(e.name) if e.kind == "line" else [sight.names[e.name]])]
        middle = (sum(p[0] for p in ends) / len(ends), sum(p[1] for p in ends) / len(ends))
        points = (middle, middle)
    else:
        points = _span(sight, entities)
        if points:  # vertices keep their meaning better than edges
            names = [sight.vertex(p) for p in points]
            if None in names:
                return tr("FreeCAD offers no point to measure from here.")
        else:
            names, points = _line_and_other(sight, entities)
            if names is None:
                return tr("FreeCAD offers no point to measure from here.")
    doc = page.Document
    doc.openTransaction("Add dimension")
    dim = _add(sight, _TYPES[key], names, points)
    if dim.getRawValue() < _EPS or math.isnan(dim.getRawValue()):
        drawing.end_change(doc, undo=True)
        return tr("This dimension does not fit the selection.")
    drawlayout.arrange(sight, _of(page, sight.view))
    drawing.end_change(doc)
    return ""


def _line_and_other(sight, entities):
    """Two parallel lines, or a line and a point: names and the two measured points."""
    line = next(e for e in entities if e.kind == "line")
    other = next(e for e in entities if e != line)
    ux, uy = _direction(sight, line)
    px, py = sight.ends(line.name)[0]
    if other.kind == "line":
        start, end = sight.ends(other.name)
        x, y, name = (start[0] + end[0]) / 2, (start[1] + end[1]) / 2, other.name
    else:
        x, y = _spot(sight, other)
        name = sight.vertex((x, y))
        if name is None:
            return None, None
    along = (x - px) * ux + (y - py) * uy
    return [line.name, name], ((px + along * ux, py + along * uy), (x, y))


def existing(page, entities):
    """Dimensions at the selection as (name, key)."""
    if not entities:
        return []
    sight = _sight(page, entities)
    groups = []
    for entity in entities:
        names = {entity.name}
        points = (sight.ends(entity.name) if entity.kind == "line"
                  else [_spot(sight, entity)] if entity.kind != "curve" else [])
        names |= {n for n, p in sight.points if any(q and near(p, q) for q in points)}
        groups.append(names)
    found = []
    for dim in dimensions(page):
        view, names = _references(dim)
        if (view == sight.view and names and set(names) <= set().union(*groups)
                and all(group & set(names) for group in groups)):
            found.append((dim.Name, _KEYS.get(dim.Type, "distance")))
    return found


def remove(page, name):
    doc = page.Document
    dim = doc.getObject(name)
    doc.openTransaction("Delete dimension")
    page.removeView(dim)
    doc.removeObject(name)
    drawlayout.draw(page)
    drawing.end_change(doc)
    return ""


# --- from the model -------------------------------------------------------------------
def model_items():
    """Bring the dimensions of the model's sketches and features onto the sheet."""
    page = drawing.active_page()
    if page is None:
        drawing.message(tr("Open a drawing first."))
        return
    sights = [Sight(v) for v in drawing.all_views(page) if plain(v)]
    if any(not s.edges for s in sights):
        drawing.message(tr("FreeCAD is still computing the views. Try again in a moment."))
        return
    sights = [s for s in sights if s.model.sketches]
    if not sights:
        drawing.message(tr("This needs a drawing of a part with sketches."))
        return
    doc = page.Document
    doc.openTransaction("Add model dimensions")
    try:
        added, present, missing = _model_items(page, sights)
        for sight in sights:
            drawlayout.arrange(sight, _of(page, sight.view))
    except Exception:
        drawing.end_change(doc, undo=True)
        raise
    drawing.end_change(doc)
    doc.recompute()
    text = tr("Dimensions added: {}.").format(added)
    if present:
        text += " " + tr("Already there: {}.").format(present)
    if missing:
        text += " " + tr("Not visible in any view: {}.").format(missing)
    drawing.message(text, 12000)


def _wishes(sights):
    """What the model defines: (type, value, size for the order, function(sight))."""
    model = sights[0].model
    for name, (sketch, _placement, _features) in model.sketches.items():
        for constraint in sketch.Constraints:
            if constraint.Driving and constraint.IsActive:
                wish = _constraint(name, sketch, constraint)
                if wish:
                    yield wish
    for feature in model.features:
        if model.length(feature):
            yield "Distance", model.length(feature), _depth(feature)
        elif feature.TypeId == "PartDesign::Fillet":
            yield "Radius", feature.Radius.Value, _single(["fillet", feature.Name])
        if feature.TypeId == "PartDesign::Hole" and not feature.Threaded:
            for sketch, _placement, users in model.sketches.values():
                if feature in users:
                    geo = next((i for i, g in enumerate(sketch.Geometry)
                                if g.TypeId == "Part::GeomCircle"
                                and not sketch.getConstruction(i)), None)
                    if geo is not None:
                        yield "Diameter", feature.Diameter.Value, _single(
                            ["round", [sketch.Name, geo, 3, "", 0], feature.Name])


def _single(reference):
    def build(sight):
        name = sight.find(reference)
        if name is None:
            return None
        center, radius = next((c, r) for n, c, r in sight.rounds() if n == name)
        return None, [name], (center, (center[0] + radius, center[1]))

    return build


def _pair(first, second, axis=None):
    """A length between two anchors; axis is the sketch direction it is measured along."""
    def build(sight):
        points = [sight.project(sight.model.point(a)) for a in (first, second)]
        names = [sight.vertex(p) for p in points]
        if None in names or names[0] == names[1]:
            return None
        kind = "Distance"
        if axis is not None:
            _sketch, placement, _features = sight.model.sketches[first[0]]
            start = sight.project(placement.multVec(V()))
            end = sight.project(placement.multVec(axis))
            if abs(end[1] - start[1]) < 1e-6:
                kind = "DistanceX"
            elif abs(end[0] - start[0]) < 1e-6:
                kind = "DistanceY"
            else:
                return None
        return kind, names, points

    return build


def _constraint(name, sketch, c):
    def anchor(geo, pos):
        return [name, geo, pos, "", 0]

    def line(geo):
        return (0 <= geo < sketch.GeometryCount
                and sketch.Geometry[geo].TypeId == "Part::GeomLineSegment")

    if c.Type in ("Diameter", "Radius"):
        if sketch.getConstruction(c.First):
            return None
        build = _single(["round", anchor(c.First, 3), ""])
        return c.Type, c.Value, build
    if c.Type in ("Distance", "DistanceX", "DistanceY"):
        axis = {"DistanceX": V(1, 0, 0), "DistanceY": V(0, 1, 0)}.get(c.Type)
        if c.FirstPos and c.SecondPos:
            pair = anchor(c.First, c.FirstPos), anchor(c.Second, c.SecondPos)
        elif c.FirstPos and c.Second == -2000:
            pair = anchor(-1, 1), anchor(c.First, c.FirstPos)
        elif not c.FirstPos and c.Second == -2000 and line(c.First):
            pair = anchor(c.First, 1), anchor(c.First, 2)
        elif c.FirstPos and not c.SecondPos and line(c.Second):
            return c.Type, c.Value, _to_line(anchor(c.First, c.FirstPos),
                                             anchor(c.Second, 1), anchor(c.Second, 2))
        else:
            return None
        return c.Type, abs(c.Value), _pair(*pair, axis)
    if c.Type == "Angle" and line(c.First) and line(c.Second):
        return c.Type, math.degrees(abs(c.Value)), _between(
            [["line", anchor(g, 1), anchor(g, 2)] for g in (c.First, c.Second)])
    return None


def _to_line(point, start, end):
    def build(sight):
        x, y = sight.project(sight.model.point(point))
        vertex, edge = sight.vertex((x, y)), sight.find(["line", start, end])
        if vertex is None or edge is None:
            return None
        names, points = _line_and_other(
            sight, [Entity("", edge, "line"), Entity("", vertex, "point")])
        return ("Distance", names, points) if names else None

    return build


def _between(lines):
    def build(sight):
        names = [sight.find(reference) for reference in lines]
        if None in names:
            return None
        ends = [p for name in names for p in sight.ends(name)]
        middle = (sum(p[0] for p in ends) / 4, sum(p[1] for p in ends) / 4)
        return "Angle", names, (middle, middle)

    return build


def _depth(feature):
    def build(sight):
        """Length of a pad or pocket, where the view shows it from the side."""
        sketch = feature.Profile[0]
        best = None
        for (one, point) in sight.model.anchors():
            if one[0] != sketch.Name or one[3] or one[1] < 0:
                continue
            for first, second in ((0, 1), (0, -1), (2, -2)):
                ends = [[*one[:3], feature.Name if s else "", s] for s in (first, second)]
                points = [sight.project(sight.model.point(e)) for e in ends]
                names = [sight.vertex(p) for p in points]
                if None in names or names[0] == names[1]:
                    continue
                flat = abs(points[0][1] - points[1][1]) < _EPS
                if not flat and abs(points[0][0] - points[1][0]) > _EPS:
                    continue
                outside = points[0][1] if flat else points[0][0]
                if best is None or outside > best[0]:
                    best = outside, ("DistanceX" if flat else "DistanceY", names, points)
        return best[1] if best else None

    return build


def _points(sight, names):
    """The two points between which a dimension on vertices or on one line measures."""
    names = list(names)
    if len(names) == 1 and names[0] in sight.by_edge and len(
            sight.by_edge[names[0]].Vertexes) == 2:
        return sight.ends(names[0])
    return [sight.names[n] for n in names if n in sight.names]


def _measured(sight, type_name, points):
    """What a horizontal or vertical dimension spans; None for the other kinds."""
    if len(points) != 2:
        return None
    axis = {"DistanceX": 0, "DistanceY": 1}.get(type_name)
    if type_name == "Distance":  # a plain length may be level or upright as well
        axis = next((i for i in (0, 1) if abs(points[0][1 - i] - points[1][1 - i]) < _EPS), None)
    if axis is None:
        return None
    # In model coordinates, because the view beside it shows the same height.
    zero = sight.view.projectPoint(V())
    along = V(*((sight.view.projectPoint(e) - zero)[axis]
                for e in (V(1, 0, 0), V(0, 1, 0), V(0, 0, 1))))
    sign = 1 if max(along, key=abs) > 0 else -1
    ends = sorted(sign * (p[axis] + sight.center[axis]) for p in points)
    return tuple(round(c, 2) + 0.0 for c in (*(along * sign), *ends))


def _model_items(page, sights):
    added = present = missing = 0
    known = [(d.Type, _references(d)) for d in dimensions(page)]
    known = {(t, view.Name, frozenset(names)) for t, (view, names) in known if view}
    places = {_measured(s, t, _points(s, names)) for s in sights
              for t, view, names in known if view == s.view.Name}
    for kind, value, build in sorted(_wishes(sights), key=lambda w: w[1]):
        for sight in sights:
            found = build(sight)
            if not found:
                continue
            type_name, names, points = found[0] or kind, found[1], found[2]
            key = (type_name, sight.view.Name, frozenset(names))
            if key in known or (type_name.startswith("Distance") and any(
                    (t, *key[1:]) in known for t in ("Distance", "DistanceX", "DistanceY")
                    if t == "Distance" or type_name == "Distance")):
                present += 1
                break
            place = _measured(sight, type_name, points)
            if place and place in places:  # e.g. holes in a row: one dimension will do
                present += 1
                break
            dim = _add(sight, type_name, names, points)
            if abs(dim.getRawValue() - value) > .01:  # shown shortened or wrongly matched
                page.removeView(dim)
                page.Document.removeObject(dim.Name)
                continue
            known.add(key)
            places.add(place)
            added += 1
            break
        else:
            missing += 1
    return added, present, missing


# --- keeping up with the model ----------------------------------------------------------
def refresh(page):
    """Point the dimensions to their geometry again. False while views are computed."""
    for item in page.Views:
        if item.TypeId in ("TechDraw::DrawViewDimension", "TechDraw::DrawViewBalloon",
                           "TechDraw::DrawViewSpreadsheet"):
            drawing.make_readable(item)
    if not centers.refresh(page):
        return False
    sights = {}
    for dim in dimensions(page):
        data = _data(dim)
        view, names = _references(dim)
        if view is None or not plain(view) or (data is None and not drawlayout.look(dim)):
            continue
        if view.Name not in sights:
            sights[view.Name] = Sight(view)
        sight = sights[view.Name]
        if not sight.edges:
            return False
        if data is None:  # not from a sketch, for example an imported part
            continue
        if any("Invalid" in body.State for body in
               [b for b, _p in sight.model.bodies] + sight.model.features):
            continue  # the view still shows the model from before the error
        now = [sight.find(reference) for reference in data["refs"]]
        lost = None in now
        auto = drawlayout.is_auto(dim)
        if not lost and now != names:
            dim.References2D = [(view, name) for name in now]
        scale = view.getScale()
        half = [h * scale for h in sight.half]
        if not lost and data.get("center"):  # stays beside its hole
            center, old = _center(sight, now[0]), data["center"]
            if center and max(abs(center[0] - old[0]), abs(center[1] - old[1])) > .01:
                dim.X = dim.X.Value + center[0] - old[0]
                dim.Y = dim.Y.Value + center[1] - old[1]
                data["center"], data["half"] = center, half
                setattr(dim, _DATA, json.dumps(data))
        elif not lost and any(abs(a - b) > .01 for a, b in zip(half, data["half"])):
            _follow(dim, data["half"], half)
            data["half"] = half
            setattr(dim, _DATA, json.dumps(data))
        if auto:
            drawlayout.keep_auto(dim)
        _mark(dim, data, lost)
        if dim.MustExecute or "Touched" in dim.State:
            dim.recompute()
    for sight in sights.values():
        dims = _of(page, sight.view)
        if not any("color" in (_data(d) or {}) for d in dims):  # else some geometry is gone
            for dim in dims:
                drawlayout.follow(dim)
            drawlayout.arrange(sight, dims)
            for dim in dims:
                if "Touched" in dim.State:
                    dim.recompute()
    drawing.refresh_parts(page)
    return True


def _follow(dim, before, now):
    """Keep the distance of a dimension from the outline of its view."""
    for axis, old, new in zip("XY", before, now):
        value = getattr(dim, axis).Value
        if abs(value) > old:
            setattr(dim, axis, value + math.copysign(1, value) * (new - old))


def _mark(dim, data, lost):
    if lost and "color" not in data:
        data["color"] = list(dim.ViewObject.Color)
        dim.ViewObject.Color = _LOST
        setattr(dim, _DATA, json.dumps(data))
    elif not lost and "color" in data:
        dim.ViewObject.Color = tuple(data.pop("color"))
        setattr(dim, _DATA, json.dumps(data))


class Keeper:
    """Watches for changes; the work is done from the controller's timer."""

    PATIENCE = 8  # ticks, because FreeCAD computes the views in the background

    def __init__(self):
        self._left = 0
        self._new = []
        self._stale = set()  # documents whose views still show the state before an undo

    def start(self):
        self._left = self.PATIENCE
        drawing.repair_defaults()
        App.addDocumentObserver(self)

    def stop(self):
        App.removeDocumentObserver(self)
        self._new = []

    # App document observer interface
    def slotRecomputedDocument(self, _doc):
        self._left = self.PATIENCE

    def slotUndoDocument(self, doc):
        self._left = self.PATIENCE
        self._stale.add(doc.Name)

    def slotRedoDocument(self, doc):
        self.slotUndoDocument(doc)

    def slotCreatedObject(self, obj):
        if obj.TypeId == "TechDraw::DrawViewDimension":
            self._new.append((obj.Document.Name, obj.Name))

    def page_shown(self):
        drawing.repair_defaults()
        self._left = self.PATIENCE

    def tick(self, busy):
        page = drawing.active_page()
        if page is None or busy or App.getActiveTransaction() is not None:
            return
        if page.Document.Name in self._stale:
            self._stale.discard(page.Document.Name)
            views = drawing.all_views(page)
            for view in views:
                view.touch()
            page.Document.recompute(views)
            return
        new, self._new = self._new, []
        for doc_name, name in new:  # made with FreeCAD's own tools
            doc = App.listDocuments().get(doc_name)
            dim = doc.getObject(name) if doc else None
            if dim is None or _data(dim):
                continue
            view, names = _references(dim)
            if view is not None and view.isDerivedFrom("TechDraw::DrawViewPart"):
                _remember(dim, Sight(view), names)
        if self._left:
            start = time.monotonic()
            if refresh(page):  # a large model is looked at less often
                self._left = max(0, self._left - (1 if time.monotonic() - start < .1 else 3))
        drawlayout.draw(page)  # also follows what was dragged
