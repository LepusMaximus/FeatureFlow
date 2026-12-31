# SPDX-License-Identifier: LGPL-2.1-or-later
"""Center marks and center lines for all holes and round parts of a drawing.

They are FreeCAD's cosmetic lines. The view stores which ones were made here, so that
they can follow the model and be taken away again.
"""
import json
import math

import FreeCAD as App
import FreeCADGui as Gui
import Part

from . import drawdims, drawing, standard
from .catalog import tr

_DATA = "FeatureFlowCenters"
_OVER = 2.5  # how far a line sticks out, in mm on the sheet
_DASH_DOT = 4
_NEAR = .05


def _axes(view):
    """Round parts as (point, direction, start, end), one for all on the same axis."""
    found = []
    for source in view.Source:
        shape = Part.getShape(source)
        turns = {}
        for face in shape.Faces:
            surface = face.Surface
            if surface.TypeId not in ("Part::GeomCylinder", "Part::GeomCone"):
                continue
            axis = App.Vector(surface.Axis)
            if max(axis, key=abs) < 0:
                axis = -axis
            foot = surface.Center - axis * surface.Center.dot(axis)
            u0, u1, v0, v1 = face.ParameterRange
            ends = [face.valueAt(u0, v).dot(axis) for v in (v0, v1)]
            key = tuple(round(c, 3) + 0.0 for c in (*axis, *foot, surface.Radius)) + (surface.TypeId,)
            entry = turns.setdefault(key, [axis, foot, 0, []])
            entry[2] += u1 - u0
            entry[3] += ends
        lines = {}
        for key, (axis, foot, turn, _ends) in turns.items():
            if turn > math.pi + .01:  # more than half round, so not a rounded edge
                lines[key[:6]] = [axis, foot, []]
        for key, (_axis, _foot, _turn, ends) in turns.items():
            if key[:6] in lines:  # with a slot or a flat, too
                lines[key[:6]][2].extend(ends)
        found += [(foot, axis, min(ends), max(ends)) for axis, foot, ends in lines.values()]
    return found


def _wanted(sight):
    """The lines a view needs, as (x1, y1, x2, y2) in model size."""
    view = sight.view
    over = _OVER / view.getScale()
    direction = App.Vector(view.Direction).normalize()
    lines = []
    for foot, axis, start, end in _axes(view):
        slant = abs(axis.dot(direction))
        a, b = (sight.project(foot + axis * at) for at in (start, end))
        if slant > 1 - 1e-6:
            seen = [(c, r) for _n, c, r in sight.rounds()
                    if math.hypot(c[0] - a[0], c[1] - a[1]) < _NEAR]
            if seen:
                (x, y), radius = max(seen, key=lambda s: s[1])
                reach = radius + over
                lines += [(x - reach, y, x + reach, y), (x, y - reach, x, y + reach)]
        elif slant < 1e-6:
            length = math.hypot(b[0] - a[0], b[1] - a[1])
            dx, dy = (b[0] - a[0]) / length * over, (b[1] - a[1]) / length * over
            lines.append((a[0] - dx, a[1] - dy, b[0] + dx, b[1] + dy))
    unique = []
    for line in lines:  # holes behind each other share one
        if not any(_equal(line, other) for other in unique):
            unique.append(line)
    return unique


def _equal(a, b):
    return all(abs(p - q) < _NEAR for p, q in zip(a, b))


def own_lines(view):
    text = getattr(view, _DATA, "")
    return json.loads(text)["lines"] if text else []


def _tags(view, lines):
    """FreeCAD gives its lines new tags with each opening, so they are found by their place."""
    return [edge.Tag for edge in view.CosmeticEdges
            if any(_equal((*edge.Start[:2], *edge.End[:2]), line) for line in lines)]


def _draw(view, lines):
    """Replace the lines made here before by these."""
    for tag in _tags(view, own_lines(view)):
        view.removeCosmeticEdge(tag)
    thin = standard.sizes(view.findParentPage())[1]
    tags = [view.makeCosmeticLine(App.Vector(a, b), App.Vector(c, d), _DASH_DOT, thin,
                                  (0.0, 0.0, 0.0, 1.0)) for a, b, c, d in lines]
    standard.dash_dot(view, tags)
    if _DATA not in view.PropertiesList:
        view.addProperty("App::PropertyString", _DATA, "FeatureFlow", "", 4)
    setattr(view, _DATA, json.dumps({"lines": lines}) if lines else "")
    view.touch()


def toggle():
    """Add the lines to the selected views, else to all; remove them if all are there."""
    page = drawing.active_page()
    if page is None:
        drawing.message(tr("Open a drawing first."))
        return
    views = [v for v in drawing.all_views(page) if drawdims.plain(v)]
    chosen = [v for v in views if v in Gui.Selection.getSelection()]
    sights = [drawdims.Sight(v) for v in chosen or views]
    if any(not s.edges for s in sights):
        drawing.message(tr("FreeCAD is still computing the views. Try again in a moment."))
        return
    wanted = [(s.view, _wanted(s)) for s in sights]
    wanted = [(view, lines) for view, lines in wanted if lines or own_lines(view)]
    if not wanted:
        drawing.message(tr("There are no holes or round parts in these views."))
        return
    done = all(_same_lines(lines, own_lines(view)) for view, lines in wanted)
    doc = page.Document
    doc.openTransaction("Center lines")
    try:
        for view, lines in wanted:
            _draw(view, [] if done else lines)
        doc.recompute([view for view, _lines in wanted])
    except Exception:
        drawing.end_change(doc, undo=True)
        raise
    drawing.end_change(doc)


def apply_standard():
    """Bring an older drawing to the lines and lettering of DIN EN ISO."""
    page = drawing.active_page()
    if page is None:
        drawing.message(tr("Open a drawing first."))
        return
    standard.use_line_standard(again=True)
    doc = page.Document
    views = drawing.all_views(page)
    items = {o.Name: o for o in [*views, *page.Views, *drawdims.dimensions(page)]}
    doc.openTransaction("Apply ISO standard")
    try:
        for item in items.values():
            standard.style(item, page)
        for view in views:
            if own_lines(view):
                _draw(view, own_lines(view))
            view.touch()
        doc.recompute()
    except Exception:
        drawing.end_change(doc, undo=True)
        raise
    drawing.end_change(doc)


def _same_lines(a, b):
    return len(a) == len(b) and all(_equal(p, q) for p, q in zip(a, b))


def refresh(page):
    """Move the lines after a change of the model. False while views are computed."""
    for view in drawing.all_views(page):
        if not own_lines(view) or not drawdims.plain(view):
            continue
        sight = drawdims.Sight(view)
        if not sight.edges:
            return False
        lines = _wanted(sight)
        # All gone may also be a model with an error: keep them until there are new ones.
        if lines and not _same_lines(lines, own_lines(view)):
            _draw(view, lines)
            page.Document.recompute([view])
    return True
