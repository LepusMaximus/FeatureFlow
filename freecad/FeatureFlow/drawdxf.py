# SPDX-License-Identifier: LGPL-2.1-or-later
"""Export a drawing as DXF with the dimensions as they stand on the sheet.

FreeCAD's export knows nothing of ordinates and interrupted lines, and places the line of a
dimension between two points of different height a little off. It gives each dimension a
layer and a block with the dimension's name, so its entities can be found and corrected:
ordinary linear dimensions stay dimensions with their exact picture, ordinates and
interrupted ones become lines, arrowheads and text.
"""
import os

import FreeCADGui as Gui
from PySide import QtWidgets

from . import drawing, drawlayout
from .catalog import tr


def _read(path):
    """The entities of a DXF file: lists of (code, value)."""
    with open(path, encoding="utf-8", errors="surrogateescape") as file:
        lines = file.read().splitlines()
    items = []
    for code, value in zip(lines[::2], lines[1::2]):
        if int(code) == 0 or not items:
            items.append([])
        items[-1].append((int(code), value))
    return items


def _value(item, code):
    return next((v for c, v in item if c == code), "")


class _Maker:
    """Makes entities with handles that are not used yet."""

    def __init__(self, items):
        used = [int(v, 16) for item in items for c, v in item[1:]
                if c == 5 and v.strip() and v != "FFFF" and _value(item, 9) == ""]
        self._next = max(used, default=0x1000) + 1

    def _entity(self, kind, owner, layer, marker, *data):
        self._next += 1
        return [(0, kind), (5, f"{self._next:X}"), (330, owner), (100, "AcDbEntity"),
                (8, layer), (100, marker), *data]

    @staticmethod
    def _points(points, first=10):
        return [(first + 10 * axis + i, f"{value:.6f}") for i, (x, y) in enumerate(points)
                for axis, value in enumerate((x, y, 0))]

    def lines(self, path, owner, layer):
        return [self._entity("LINE", owner, layer, "AcDbLine", *self._points(pair))
                for pair in zip(path, path[1:])]

    def solid(self, shape, owner, layer):
        return self._entity("SOLID", owner, layer, "AcDbTrace",
                            *self._points([*shape, shape[-1]]))

    def text(self, text, x, y, height, angle, owner, layer):
        place = self._points([(x, y)])
        middle = self._points([(x, y)], 11)
        return self._entity("TEXT", owner, layer, "AcDbText", *place, (40, f"{height:g}"),
                            (1, text), (50, f"{angle:g}"), (7, "STANDARD"), (72, "1"), *middle,
                            (100, "AcDbText"), (73, "2"))


def _picture(dim, wanted):
    """(lines, filled shapes, whether they are drawn by symbols) on the sheet."""
    own = {key.split(":")[1]: what for key, what in wanted.items()
           if key.split(":")[0] == dim.Name}
    lines = [p for what in own.values() for p in what[0]]
    filled = [f for what in own.values() for f in what[3]]
    if "line" in own or drawlayout.look(dim).get("ordinate") is not None:
        return lines, filled, True
    x, y = drawlayout.position(dim.References2D[0][0])
    extensions, line, heads = drawlayout.full_lines(dim)
    rest = [line] if own else [*extensions, line]
    for head in heads:
        solid, shape = drawlayout.head_shape(head, dim.ViewObject.ArrowStyle)
        if shape:
            (filled if solid else rest).append(
                drawlayout.shifted(shape, x, y) if solid else shape)
    return lines + [drawlayout.shifted(p, x, y) for p in rest], filled, bool(own)


def correct(page, path):
    """Bring the linear dimensions of an exported file in line with the sheet."""
    items = _read(path)
    maker = _Maker(items)
    wanted = drawlayout._wanted_lines(page)
    dims = {d.Name: d for d in drawlayout._dimensions(page) if drawlayout._is_iso(d)}
    pictures = {}
    for name, dim in dims.items():
        try:
            pictures[name] = _picture(dim, wanted)
        except (ValueError, IndexError):  # its geometry is gone
            continue
    space = next((_value(i, 5) for i in items
                  if i[0][1] == "BLOCK_RECORD" and _value(i, 2) == "*MODEL_SPACE"), "")
    out, section, block = [], "", None

    def drawn(name, owner):
        dim, (lines, filled, _own) = dims[name], pictures[name]
        x, y = drawlayout.position(dim.References2D[0][0])
        text = next((_value(i, 1) for i in items if i[0][1] == "DIMENSION"
                     and _value(i, 8) == name), "")
        for line in lines:
            out.extend(maker.lines(line, owner, name))
        for shape in filled:
            out.append(maker.solid(shape, owner, name))
        out.append(maker.text(text, dim.X.Value + x, dim.Y.Value + y,
                              dim.ViewObject.Fontsize.Value, drawlayout.line_angle(dim), owner, name))

    for item in items:
        kind = item[0][1]
        if kind == "SECTION":
            section = _value(item, 2)
        if kind == "BLOCK_RECORD" or kind == "BLOCK":
            name = _value(item, 2).lstrip("*")
            block = name if kind == "BLOCK" and name in pictures else None
            if name in pictures and pictures[name][2]:
                continue
            out.append(item)
            if block:
                drawn(name, _value(item, 330))
        elif section == "BLOCKS" and block:
            if kind == "ENDBLK":
                if not pictures[block][2]:
                    out.append(item)
                block = None
        elif section == "ENTITIES" and kind == "DIMENSION" and _value(item, 8) in pictures:
            name = _value(item, 8)
            if pictures[name][2]:
                drawn(name, space)
            else:
                out.append(_placed(dims[name], item))
        else:
            out.append(item)
    with open(path, "w", encoding="utf-8", errors="surrogateescape", newline="") as file:
        file.write("".join(f"{code:3d}\n{value}\n" for item in out for code, value in item))


def _placed(dim, item):
    """The dimension with its line where it is on the sheet."""
    x, y = drawlayout.position(dim.References2D[0][0])
    line = drawlayout.full_lines(dim)[1]
    at = {10: line[1][0] + x, 20: line[1][1] + y}
    if dim.Type == "DistanceY" and all(c != 50 for c, _v in item):
        item = [*item[:-1], (50, "90"), item[-1]]
    return [(c, f"{at[c]:.6f}" if c in at else v) for c, v in item]


def write(page, path):
    import TechDraw

    drawlayout.draw(page)
    TechDraw.writeDXFPage(page, path)
    correct(page, path)


def export():
    page = drawing.active_page()
    if page is None:
        drawing.message(tr("Open a drawing first."))
        return
    folder = os.path.dirname(page.Document.FileName) or os.path.expanduser("~")
    path, _kind = QtWidgets.QFileDialog.getSaveFileName(
        Gui.getMainWindow(), tr("Export DXF"), os.path.join(folder, page.Label + ".dxf"),
        "DXF (*.dxf)")
    if not path:
        return
    try:
        write(page, path)
    except OSError as error:
        drawing.message(str(error))
        return
    drawing.message(tr("Saved: {}").format(os.path.basename(path)))
