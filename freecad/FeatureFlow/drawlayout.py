# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tidy dimensions on a drawing: even spacing, ordinates with jogs, interrupted lines.

FreeCAD has neither ordinate dimensions nor interrupted lines. The numbers stay FreeCAD's
own dimensions, shown without their lines, and those lines and arrows are drawn by symbols
on the sheet. So they are also there in print, PDF and without this addon.

What a dimension should look like is kept in its property LOOK: "ordinate" (0 measured
along x, 1 along y), "gap" (interrupt the lines), "at" (where it was placed automatically;
a dimension moved by hand is no longer there and is left alone).
Lengths are in mm on the sheet with y upward.
"""
import json
import math

import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import drawing
from .catalog import tr

LOOK = "FeatureFlowLook"
LINES = "FeatureFlowLines"
NEAR, STEP = 10, 7  # first dimension line to the outline, and each further one
_GAP = 1.0  # half of an interruption
_STRAIGHT = .5  # a number this little aside needs no jog
_PIXEL = .1  # size on the sheet, in mm, of one unit in a picture without a unit of length
_LINEAR = ("Distance", "DistanceX", "DistanceY")
_MARGINS = (20, 10, 10, 10)  # frame of an ISO sheet: left, bottom, right, top


# --- what is stored ---------------------------------------------------------------
def look(dim):
    text = getattr(dim, LOOK, "")
    return json.loads(text) if text else {}


def set_look(dim, **changes):
    before = look(dim)
    data = {k: v for k, v in {**before, **changes}.items() if v is not None}
    if data == before:
        return
    if LOOK not in dim.PropertiesList:
        dim.addProperty("App::PropertyString", LOOK, "FeatureFlow", "", 4)
    setattr(dim, LOOK, json.dumps(data))


def is_auto(dim):
    at = look(dim).get("at")
    return bool(at) and abs(at[0] - dim.X.Value) < .01 and abs(at[1] - dim.Y.Value) < .01


def keep_auto(dim):
    set_look(dim, at=[round(dim.X.Value, 4), round(dim.Y.Value, 4)])


# --- geometry of a dimension --------------------------------------------------------
def _view(dim):
    return dim.References2D[0][0] if dim.References2D else None


def _reference_names(dim):
    return [name for _view_, names in dim.References2D
            for name in ((names,) if isinstance(names, str) else names)]


def _height(dim):
    return dim.ViewObject.Fontsize.Value


def _text_size(dim):
    """Width and height of the number, roughly."""
    text = f"{dim.getRawValue():.2f}".rstrip("0").rstrip(".")
    extra = {"Diameter": 1, "Radius": 1, "Angle": 1, "Angle3Pt": 1}.get(dim.Type, 0)
    height = _height(dim)
    return (max(len(text), 1) + extra) * height * .65, height * 1.2


def _measured(dim):
    """The two measured points relative to the view."""
    if look(dim).get("ordinate") is not None:
        view, scale = _view(dim), _view(dim).getScale()
        points = [view.getVertexByIndex(int(name[6:])).Point for name in _reference_names(dim)]
        return [(p.x * scale, p.y * scale) for p in points]
    return [(p.x, -p.y) for p in dim.getLinearPoints()]


def _axis(dim):
    """0 for a level dimension, 1 for an upright one, None for all others."""
    if dim.Type not in _LINEAR:
        return None
    if dim.Type != "Distance":
        return 0 if dim.Type == "DistanceX" else 1
    (ax, ay), (bx, by) = _measured(dim)
    return 0 if abs(ay - by) < .01 else 1 if abs(ax - bx) < .01 else None


def _line_level(dim, axis):
    """Height of the dimension line; the number stands above it or to its left."""
    return dim.Y.Value - _height(dim) if axis == 0 else dim.X.Value + _height(dim)


# --- even spacing --------------------------------------------------------------------
def spread(wanted, sizes):
    """Positions as near as possible to the wanted ones, so that nothing overlaps."""
    offsets, blocks = [0], []
    for a, b in zip(sizes, sizes[1:]):
        offsets.append(offsets[-1] + (a + b) / 2)
    for at, offset in zip(wanted, offsets):
        blocks.append([at - offset, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            total, count = blocks.pop()
            blocks[-1][0] += total
            blocks[-1][1] += count
    level = [total / count for total, count in blocks for _i in range(count)]
    return [a + b for a, b in zip(level, offsets)]


def _move(dim, x, y):
    if abs(dim.X.Value - x) > .005 or abs(dim.Y.Value - y) > .005:
        dim.X, dim.Y = x, y
    keep_auto(dim)


def position(view):
    """Center of a view on the sheet."""
    x, y = view.X.Value, view.Y.Value
    for parent in view.InList:  # lists the group twice for its front view
        if parent.isDerivedFrom("TechDraw::DrawProjGroup") and view in parent.Views:
            return x + parent.X.Value, y + parent.Y.Value
    return x, y


def _others(page, view):
    """The space that the other views take up: (x1, y1, x2, y2) on the sheet."""
    found = []
    for other in drawing.all_views(page):
        if other == view:
            continue
        boxes, scale = [], other.getScale()
        while True:
            try:
                boxes.append(other.getEdgeByIndex(len(boxes)).BoundBox)
            except ValueError:  # past the last one
                break
        if boxes:
            x, y = position(other)
            found.append((x + min(b.XMin for b in boxes) * scale,
                          y + min(b.YMin for b in boxes) * scale,
                          x + max(b.XMax for b in boxes) * scale,
                          y + max(b.YMax for b in boxes) * scale))
    return found


def _room(page, view, axis, side, span, others, height):
    """How far a dimension line may be from the center of the view."""
    middle = position(view)[1 - axis]
    start = position(view)[axis]
    number = 1.6 * height if side == (1 if axis == 0 else -1) else 0
    size = page.PageHeight if axis == 0 else page.PageWidth
    low, high = (_MARGINS[1], _MARGINS[3]) if axis == 0 else (_MARGINS[0], _MARGINS[2])
    room = size - high - middle if side > 0 else middle - low
    for box in others:
        if box[axis] < start + span[1] and box[axis + 2] > start + span[0]:
            away = box[1 - axis] - middle if side > 0 else middle - box[3 - axis]
            if away > 0:
                room = min(room, away)
    return room - 2 - number


def arrange(sight, dims, everything=False):
    """Place the dimensions of a view: 10 mm to the outline, then 7 mm each, short ones inside.

    Those moved by hand keep their place, unless everything is to be arranged.
    """
    view, scale = sight.view, sight.view.getScale()
    page = view.findParentPage()
    ordinates, linear = {}, {0: [], 1: []}
    for dim in dims:
        try:
            axis = _axis(dim)
            if axis is None or len(_measured(dim)) != 2:
                continue
        except (ValueError, IndexError):  # its geometry is gone at the moment
            continue
        free = everything or is_auto(dim)
        if look(dim).get("ordinate") is not None:
            side = 1 if (dim.Y.Value if axis == 0 else dim.X.Value) > 0 else -1
            ordinates.setdefault((axis, side), []).append((dim, free))
        else:
            linear[axis].append((dim, free))
    used = {key: _arrange_ordinates(items, sight.half[1 - key[0]] * scale, *key)
            for key, items in ordinates.items()}
    for axis in (0, 1):
        edge = sight.half[1 - axis] * scale
        placed = {1: [], -1: []}  # (low, high, level)
        waiting = []
        for dim, free in linear[axis]:
            ends = sorted(p[axis] for p in _measured(dim))
            level = _line_level(dim, axis)
            side = 1 if level > 0 else -1
            if free:
                waiting.append((ends[1] - ends[0], dim.Name, dim, ends, side))
            else:
                placed[side].append((*ends, abs(level)))
        others = _others(page, view) if waiting else []
        for _length, _name, dim, ends, side in sorted(waiting, key=lambda w: w[:2]):
            middle, half = sum(ends) / 2, max(ends[1] - ends[0], _text_size(dim)[0]) / 2
            low, high = middle - half, middle + half
            height = _height(dim)

            def row(at):
                level = edge + NEAR if (axis, at) not in used else used[axis, at] + STEP
                over = [p[2] for p in placed[at] if p[0] < high - .5 and p[1] > low + .5]
                while any(abs(o - level) < STEP - .01 for o in over):
                    level += STEP
                return level

            level = row(side)
            if level > _room(page, view, axis, side, (low, high), others, height) and (
                    row(-side) <= _room(page, view, axis, -side, (low, high), others, height)):
                side = -side  # else it would run into another view or the frame of the sheet
                level = row(side)
            placed[side].append((low, high, level))
            line = side * level
            _move(dim, *((middle, line + height) if axis == 0 else (line - height, middle)))


def _arrange_ordinates(items, edge, axis, side):
    """Numbers in one line beside the view. Returns how far out they reach."""
    items = sorted(((_measured(dim)[1][axis], dim.Name, dim) for dim, free in items if free))
    depth = max((_text_size(d)[1 - axis] for *_n, d in items), default=0)
    if items:
        sizes = [_text_size(d)[axis] * (1.15 if axis == 0 else 1.1) for *_n, d in items]
        for (_at, _name, dim), along in zip(items, spread([i[0] for i in items], sizes)):
            out = side * (edge + NEAR + _text_size(dim)[1 - axis] / 2)
            _move(dim, *((along, out) if axis == 0 else (out, along)))
    return edge + NEAR + depth


def follow(dim):
    """Keep the jog of an ordinate moved by hand when its point moves."""
    axis = look(dim).get("ordinate")
    if axis is None:
        return
    try:
        at = round(_measured(dim)[1][axis], 3)
    except (ValueError, IndexError):  # its geometry is gone at the moment
        return
    before = look(dim).get("point")
    if before is not None and abs(at - before) > .01 and not is_auto(dim):
        name = "XY"[axis]
        setattr(dim, name, getattr(dim, name).Value + at - before)
    set_look(dim, point=at)


# --- lines -------------------------------------------------------------------------
def _ordinate_line(dim):
    """From the measured point to the number, with a jog if the number stands aside."""
    axis = look(dim)["ordinate"]
    point = _measured(dim)[1]
    start, foot = point[1 - axis], point[axis]
    end, along = (dim.Y.Value, dim.X.Value) if axis == 0 else (dim.X.Value, dim.Y.Value)
    side = 1 if end > start else -1
    end -= side * (_text_size(dim)[1 - axis] / 2 + .8)
    path = [(foot, start), (foot, end)]
    if abs(along - foot) > _STRAIGHT:
        last = end - side * 2
        knee = last - side * min(abs(along - foot), 6)  # up to 45 degrees, outside the part
        if (knee - start) * side < 1:
            knee = start + side * min(1, abs(last - start) / 2)
        path = [(foot, start), (foot, knee), (along, last), (along, end)]
    return path if axis == 0 else [(y, x) for x, y in path]


def _is_iso(dim):
    """Whether the number stands along its line, the only style whose lines are drawn here."""
    return dim.Type in _LINEAR and dim.ViewObject.StandardAndStyle == "ISO Oriented"


def full_lines(dim):
    """The lines of a linear dimension as FreeCAD places them after ISO.

    Returns (extension lines, dimension line, arrowheads): lists of points, and a
    (tip, direction, size) for each arrowhead.
    """
    points = _measured(dim)
    if dim.Type == "Distance":
        ux, uy = points[1][0] - points[0][0], points[1][1] - points[0][1]
        length = math.hypot(ux, uy) or 1
        ux, uy = ux / length, uy / length
        if ux < -1e-6 or abs(ux) <= 1e-6 and uy < 0:  # the number reads from below or right
            ux, uy = -ux, -uy
    else:
        ux, uy = (1, 0) if dim.Type == "DistanceX" else (0, 1)
    x, y, size = dim.X.Value, dim.Y.Value, dim.ViewObject.Arrowsize.Value
    level = -uy * x + ux * y - _height(dim)
    middle, half = ux * x + uy * y, _text_size(dim)[0] / 2 + .5

    def at(along):
        return along * ux - level * uy, along * uy + level * ux

    ends = sorted((ux * px + uy * py, (px, py)) for px, py in points)
    (low, _p), (high, _q) = ends
    beside = middle - half < low or middle + half > high
    flipped = beside != dim.ViewObject.FlipArrowheads
    tail = 2 * size if flipped else 0
    line = [at(min(low - tail, middle - half if beside else low)),
            at(max(high + tail, middle + half if beside else high))]
    turn = -1 if flipped else 1
    heads = [(at(low), (-ux * turn, -uy * turn), size), (at(high), (ux * turn, uy * turn), size)]
    over, extensions = 8 * dim.ViewObject.LineWidth.Value, []
    for along, point in ends:
        tip = at(along)
        reach = math.dist(point, tip)
        if reach > .01:
            more = 1 + over / reach
            extensions.append([point, (point[0] + (tip[0] - point[0]) * more,
                                       point[1] + (tip[1] - point[1]) * more)])
    return extensions, line, heads


def _parts(dim):
    """(extension lines, other lines) as lists of points; ([], []) if not drawn yet."""
    data = look(dim)
    if data.get("ordinate") is not None:
        return [_ordinate_line(dim)], []
    if data.get("gap") and _is_iso(dim):
        extensions, line, _heads = full_lines(dim)
        return extensions, [line]
    scale = _view(dim).getScale()
    arrows = [(p.x * scale, p.y * scale) for p in dim.getArrowPositions()]
    if len(arrows) != 2 or math.dist(*arrows) < 1e-6:
        return [], []
    if dim.Type in ("Diameter", "Radius"):
        ends = [*arrows, (dim.X.Value, dim.Y.Value)]
        return [], [list(max(((a, b) for a in ends for b in ends), key=lambda e: math.dist(*e)))]
    if dim.Type not in _LINEAR:
        return [], []
    a, b = arrows
    length = math.dist(a, b)
    ux, uy = (b[0] - a[0]) / length, (b[1] - a[1]) / length

    def aside(p, q):
        return abs((q[0] - p[0]) * ux + (q[1] - p[1]) * uy)

    points = _measured(dim)
    if aside(points[0], a) > aside(points[0], b):
        points.reverse()
    over, lines = 8 * dim.ViewObject.LineWidth.Value, []
    for point, tip in zip(points, arrows):
        reach = math.dist(point, tip)
        if reach > .01:
            more = 1 + over / reach
            lines.append([point, (point[0] + (tip[0] - point[0]) * more,
                                  point[1] + (tip[1] - point[1]) * more)])
    return lines, [[a, b]]


def _label(dim):
    """The number as (x1, y1, x2, y2)."""
    width, height = _text_size(dim)
    if _axis(dim) == 1 and look(dim).get("ordinate") is None:
        width, height = height, width
    x, y = dim.X.Value, dim.Y.Value
    return x - width / 2, y - height / 2, x + width / 2, y + height / 2


def _crossing(p, q, a, b):
    """Where the line p-q crosses the inside of a-b, as a share of p-q with half the gap."""
    dx, dy, ex, ey = q[0] - p[0], q[1] - p[1], b[0] - a[0], b[1] - a[1]
    cross = dx * ey - dy * ex
    length, other = math.hypot(dx, dy), math.hypot(ex, ey)
    if length < 1e-6 or other < 1e-6 or abs(cross) < .05 * length * other:
        return None
    t = ((a[0] - p[0]) * ey - (a[1] - p[1]) * ex) / cross
    s = ((a[0] - p[0]) * dy - (a[1] - p[1]) * dx) / cross
    if not 0 < t < 1 or not .3 / other < s < 1 - .3 / other:
        return None
    half = _GAP * other / abs(cross)  # wider for a flat angle; per length of p-q
    return t - half, t + half


def _inside(p, q, box):
    """The share of p-q that lies in a box."""
    low, high = 0, 1
    for i in (0, 1):
        step = q[i] - p[i]
        if abs(step) < 1e-9:
            if not box[i] < p[i] < box[i + 2]:
                return None
            continue
        a, b = sorted(((box[i] - p[i]) / step, (box[i + 2] - p[i]) / step))
        low, high = max(low, a), min(high, b)
    return (low, high) if low < high else None


def _interrupt(path, lines, boxes, tips=()):
    """The pieces of a path that remain beside other lines and numbers.

    Lines through one of the tips are not crossings: there, another dimension ends as well.
    """
    pieces = []
    for p, q in zip(path, path[1:]):
        gaps = [_crossing(p, q, a, b) for line in lines for a, b in zip(line, line[1:])]
        gaps = [g for g in gaps if g and not any(math.dist(tip, (
            p[0] + (q[0] - p[0]) * sum(g) / 2, p[1] + (q[1] - p[1]) * sum(g) / 2)) < .3
            for tip in tips)]
        gaps += [_inside(p, q, box) for box in boxes]
        at = 0
        for low, high in [*sorted(g for g in gaps if g), (1, 1)]:
            if low > at + 1e-6:
                ends = [(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t) for t in (at, low)]
                if pieces and math.dist(pieces[-1][-1], ends[0]) < 1e-6:
                    pieces[-1].append(ends[1])
                else:
                    pieces.append(ends)
            at = max(at, high)
    return pieces


def _dimensions(page):
    return [d for d in page.Views if d.isDerivedFrom("TechDraw::DrawViewDimension")
            and _view(d) is not None and not d.References3D]


def shifted(path, x, y):
    return [(px + x, py + y) for px, py in path]


def geometry(page):
    """[dimension, extension lines, other lines, number], all on the sheet."""
    found = []
    for dim in _dimensions(page):
        try:
            extensions, others = _parts(dim)
        except (ValueError, IndexError):  # its geometry is gone at the moment
            continue
        x, y = position(_view(dim))
        a, b, c, d = _label(dim)
        found.append((dim, [shifted(line, x, y) for line in extensions],
                      [shifted(line, x, y) for line in others], (a + x, b + y, c + x, d + y)))
    return found


def head_shape(head, style):
    """(filled, points) of an arrowhead: 3 : 1 as in FreeCAD."""
    (x, y), (dx, dy), size = head
    back, wide = (x - dx * size, y - dy * size), size / 6
    one = back[0] - dy * wide, back[1] + dx * wide
    two = back[0] + dy * wide, back[1] - dx * wide
    if style == "None":
        return False, []
    if style == "Open arrow":
        return False, [one, (x, y), two]
    if style == "Tick":
        slant = (dx - dy) * size * .35, (dy + dx) * size * .35
        return False, [(x - slant[0], y - slant[1]), (x + slant[0], y + slant[1])]
    return True, [one, (x, y), two]


def _wanted_lines(page):
    """{key: (pieces, color, width, filled shapes)}: what the symbols have to show."""
    everything = geometry(page)
    wanted = {}
    for index, (dim, extensions, others, _box) in enumerate(everything):
        data = look(dim)
        gap = data.get("gap")
        if data.get("ordinate") is None and not gap:
            continue
        lines, strong, boxes = [], [], []
        if gap:
            for other, (item, ext, rest, box) in enumerate(everything):
                if item != dim:
                    # Extension lines give way to dimension lines. Of two interrupted lines
                    # of the same kind, only one does.
                    second = look(item).get("gap") and other > index
                    lines += rest if second else rest + ext
                    strong += ([] if second else rest) + ([] if look(item).get("gap") else ext)
                    boxes.append((box[0] - .5, box[1] - .3, box[2] + .5, box[3] + .3))
        color = "#%02x%02x%02x" % tuple(round(c * 255) for c in dim.ViewObject.Color[:3])
        width = dim.ViewObject.LineWidth.Value
        for number, path in enumerate(extensions):
            pieces = _interrupt(path, lines, boxes)
            if pieces:
                wanted[f"{dim.Name}:{number}"] = pieces, color, width, []
        if gap and data.get("ordinate") is None and _is_iso(dim):
            x, y = position(_view(dim))
            heads = [((tip[0] + x, tip[1] + y), way, size)
                     for tip, way, size in full_lines(dim)[2]]
            pieces, filled = _interrupt(
                others[0], strong, boxes, [head[0] for head in heads]), []
            if len(pieces) == 1 and math.dist(*others[0]) - math.dist(
                    pieces[0][0], pieces[0][-1]) < 1e-6:
                continue
            for head in heads:
                (tx, ty), (dx, dy), size = head
                # An arrowhead always keeps its bit of line.
                pieces.append([(tx, ty), (tx - dx * size, ty - dy * size)])
                solid, shape = head_shape(head, dim.ViewObject.ArrowStyle)
                if shape:
                    (filled if solid else pieces).append(shape)
            wanted[f"{dim.Name}:line"] = pieces, color, width, filled
    return wanted


def _svg(pieces, color, line, filled=()):
    """The picture and its center on the sheet."""
    xs, ys = zip(*(p for piece in [*pieces, *filled] for p in piece))
    middle = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    # With a size in mm, FreeCAD rounds, which stretches narrow pictures.
    pixels = [math.ceil((max(v) - min(v) + 2 * line) / _PIXEL) for v in (xs, ys)]
    width, height = (n * _PIXEL for n in pixels)
    left, high = middle[0] - width / 2, middle[1] + height / 2

    def path(piece, more=""):
        return ('<path d="M' + "L".join(f"{x - left:.3f} {high - y:.3f}" for x, y in piece)
                + f'"{more}/>')

    paths = "".join(map(path, pieces)) + "".join(
        path(piece, f' fill="{color}" stroke="none"') for piece in filled)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" version="1.1" width="{pixels[0]}" '
            f'height="{pixels[1]}" viewBox="0 0 {width:.1f} {height:.1f}"><g fill="none" '
            f'stroke="{color}" stroke-width="{line:g}">{paths}</g></svg>'), middle


def draw(page):
    """Bring the drawn lines up to date. Changes nothing if they are.

    One symbol for each line: a symbol takes the clicks on its whole rectangle.
    """
    present = {getattr(v, LINES): v for v in page.Views if LINES in v.PropertiesList}
    if not present and not any(look(d).get("ordinate") is not None or look(d).get("gap")
                               for d in _dimensions(page)):
        return
    wanted = _wanted_lines(page)
    for dim in _dimensions(page):
        if look(dim).get("gap") and look(dim).get("ordinate") is None:
            # FreeCAD draws the dimension line as long as nothing interrupts it.
            extent = "None" if dim.Name + ":line" in wanted else "Confined"
            if dim.ViewObject.RenderingExtent != extent:
                dim.ViewObject.RenderingExtent = extent
    for key, symbol in present.items():
        if key not in wanted:
            page.removeView(symbol)
            page.Document.removeObject(symbol.Name)
    for key, what in wanted.items():
        text, (x, y) = _svg(*what)
        symbol = present.get(key)
        if symbol is None:
            symbol = page.Document.addObject("TechDraw::DrawViewSymbol", "DimensionLine")
            symbol.addProperty("App::PropertyString", LINES, "FeatureFlow", "", 4)
            setattr(symbol, LINES, key)
            symbol.Label = tr("Dimension line")
            symbol.ViewObject.ShowInTree = False
            page.addView(symbol)
            symbol.ScaleType, symbol.Scale = "Custom", 1
            symbol.ViewObject.StackOrder = 100  # over the views, below the numbers
        if symbol.Symbol != text:
            symbol.Symbol = text
        if abs(symbol.X.Value - x) > .001 or abs(symbol.Y.Value - y) > .001:
            symbol.X, symbol.Y = x, y
        if "Touched" in symbol.State:
            symbol.recompute()
    _turn_numbers(page, wanted)


def line_angle(dim):
    """Direction of the number in degrees."""
    if look(dim).get("ordinate") is not None:
        return 0.
    (ax, ay), (bx, by) = full_lines(dim)[1]
    return math.degrees(math.atan2(by - ay, bx - ax))


def _turn_numbers(page, wanted):
    """FreeCAD lays the number of a dimension without lines level; turn it back."""
    angles = {}
    for dim in _dimensions(page):
        if dim.Name + ":line" in wanted and abs(line_angle(dim)) > .01:
            angles[dim.Name] = -line_angle(dim)
    shown, widget = drawing.active_page(), drawing.page_widget() if angles else None
    # The same page comes as another Python object from the view.
    if widget is None or (shown.Document.Name, shown.Name) != (page.Document.Name, page.Name):
        return
    for item in widget.scene().items():
        angle = angles.get(item.data(1)) if item.data(0) == "QGIV" else None
        if angle is None:
            continue
        for child in item.childItems():
            if (isinstance(child, QtWidgets.QGraphicsObject)
                    and not isinstance(child, QtWidgets.QGraphicsTextItem)
                    and abs(child.rotation() - angle) > .01):
                child.setRotation(angle)


def owner(obj):
    """The dimension that a drawn line belongs to, or None for other objects."""
    key = getattr(obj, LINES, "")
    return obj.Document.getObject(key.split(":")[0]) if key else None


# --- commands -------------------------------------------------------------------------
def _change(page, name, action):
    doc = page.Document
    doc.openTransaction(name)
    try:
        action()
        doc.recompute()
        draw(page)
    except Exception:
        drawing.end_change(doc, undo=True)
        raise
    drawing.end_change(doc)


def _chosen(page):
    selected = Gui.Selection.getSelection()
    return [d for d in _dimensions(page) if d in selected]


def arrange_all():
    """Arrange the dimensions of the sheet, or only those of the selected views."""
    from . import drawdims

    page = drawing.active_page()
    if page is None:
        drawing.message(tr("Open a drawing first."))
        return
    chosen = Gui.Selection.getSelection()
    views = {_view(d).Name: _view(d) for d in _dimensions(page)}
    some = [v for v in views.values() if v in chosen or any(
        d in chosen and _view(d) == v for d in _dimensions(page))]

    def run():
        for view in some or views.values():
            arrange(drawdims.Sight(view), [d for d in _dimensions(page) if _view(d) == view], True)

    _change(page, "Arrange dimensions", run)


def can_interrupt(dim):
    return dim.Type in _LINEAR


def interrupt(page, dims, on):
    def run():
        for dim in dims:
            set_look(dim, gap=True if on else None)
            if look(dim).get("ordinate") is None:
                dim.ViewObject.RenderingExtent = "Confined" if on else "Normal"

    _change(page, "Interrupt lines", run)


def toggle_interrupt():
    """For the selected dimensions, else for all of the sheet."""
    page = drawing.active_page()
    if page is None:
        drawing.message(tr("Open a drawing first."))
        return
    dims = [d for d in _chosen(page) or _dimensions(page) if can_interrupt(d)]
    if not dims:
        drawing.message(tr("There are no dimensions with extension lines here."))
        return
    interrupt(page, dims, not all(look(d).get("gap") for d in dims))


def jog(page, dim, on):
    """A bend in the line of an ordinate; its size follows the number when that is dragged."""
    def run():
        axis = look(dim)["ordinate"]
        at = _measured(dim)[1][axis]
        setattr(dim, "XY"[axis], at + (_text_size(dim)[axis] if on else 0))

    _change(page, "Jog", run)


def has_jog(dim):
    axis = look(dim)["ordinate"]
    return abs(getattr(dim, "XY"[axis]).Value - _measured(dim)[1][axis]) > _STRAIGHT


# --- right click ------------------------------------------------------------------------
def dimension_at(page, x, y, reach):
    """The dimension at a point of the sheet, numbers first."""
    best = None
    for dim, extensions, others, box in geometry(page):
        if box[0] - .5 <= x <= box[2] + .5 and box[1] - .5 <= y <= box[3] + .5:
            return dim
        for line in extensions + others:
            for a, b in zip(line, line[1:]):
                length = math.dist(a, b)
                share = 0 if length < 1e-9 else max(0, min(1, (
                    (x - a[0]) * (b[0] - a[0]) + (y - a[1]) * (b[1] - a[1])) / length ** 2))
                away = math.dist((x, y), (a[0] + share * (b[0] - a[0]), a[1] + share * (b[1] - a[1])))
                if away < reach and (best is None or away < best[0]):
                    best = away, dim
    return best[1] if best else None


def menu(page, dim, parent=None):
    """The menu for a dimension, or None for one without lines to change."""
    if not can_interrupt(dim):
        return None
    found = QtWidgets.QMenu(parent)
    chosen = [d for d in _chosen(page) if can_interrupt(d)]
    dims = chosen if dim in chosen else [dim]
    # Run later: the menu has to be closed before its dimension is drawn anew.
    def add(text, run, checked=None):
        action = found.addAction(text)
        if checked is not None:
            action.setCheckable(True)
            action.setChecked(checked)
        action.triggered.connect(lambda *_a: QtCore.QTimer.singleShot(0, run))

    gap = bool(look(dim).get("gap"))
    add(tr("Interrupt lines at crossings"), lambda: interrupt(page, dims, not gap), gap)
    if look(dim).get("ordinate") is not None and not look(dim).get("zero"):
        bent = has_jog(dim)
        add(tr("Jog"), lambda: jog(page, dim, not bent), bent)
    found.addSeparator()
    add(tr("Arrange Dimensions"), arrange_all)
    return found


class RightClick(QtCore.QObject):
    """Shows the menu on dimensions; elsewhere FreeCAD's own menu appears."""

    def __init__(self, busy):
        super().__init__()
        self._busy = busy
        self._seen = "FeatureFlowMenu"
        self.shown = None

    def watch(self, view):
        port = view.viewport()
        if not port.property(self._seen):
            port.setProperty(self._seen, True)
            port.installEventFilter(self)

    def leave(self, view):
        if view is not None and view.viewport().property(self._seen):
            view.viewport().setProperty(self._seen, False)
            view.viewport().removeEventFilter(self)

    def eventFilter(self, _port, event):
        if event.type() != QtCore.QEvent.ContextMenu or self._busy():
            return False
        page, view = drawing.active_page(), drawing.page_widget()
        if page is None or view is None:
            return False
        at = view.mapToScene(event.pos())
        reach = max(1, 5 / max(view.transform().m11() * 10, 1e-6))  # at least 5 pixels
        dim = dimension_at(page, at.x() / 10, -at.y() / 10, reach)
        self.shown = menu(page, dim, view) if dim is not None else None
        if self.shown is None:
            return False
        self.shown.popup(event.globalPos())
        return True
