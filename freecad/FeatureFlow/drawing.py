# SPDX-License-Identifier: LGPL-2.1-or-later
"""Drawings in one step: the sheet with its views, and the parts list with balloons.

Everything is stored as ordinary TechDraw objects.
"""
import os

import FreeCAD as App
import FreeCADGui as Gui
import Part
from PySide import QtCore, QtWidgets

from . import standard
from .catalog import N, command, tr

V = App.Vector
SCALES = (10, 5, 2, 1, .5, .2, .1, .05, .02, .01, .005, .002, .001)
GAP = 32  # between views in mm, room for a few rows of dimensions
FRAME = (25, 15)  # distance of the usable area from the left and the other sheet edges
TITLE = (190, 68)  # sheet area of the title block and the symbol on top of it, bottom right
ROW, PIXEL = 7.94, 25.4 / 96  # height of a parts list row, size of a spreadsheet pixel
ISO, ISO_X = V(1, -1, 1), V(1, 1, 0)
COLUMNS = (("A", N("Item"), 60), ("B", N("Part"), 330), ("C", N("Quantity"), 90))
WIDTH = sum(c[2] for c in COLUMNS)
PART_PROPERTY = "FeatureFlowPart"


def message(text, time=8000):
    Gui.getMainWindow().statusBar().showMessage(text, time)


def page_widget():
    """The graphics view of the drawing sheet in front, or None."""
    if active_page() is None:
        return None
    return next((v for v in Gui.getMainWindow().findChildren(QtWidgets.QGraphicsView)
                 if v.isVisible() and "QGVPage" in v.metaObject().className()), None)


def active_page():
    view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
    return view.getPage() if hasattr(view, "getPage") else None


def repair_defaults():
    """Undo a slip of FreeCAD 1.1 that leaves drawings without arrowheads.

    Confirming its preferences, for example to choose a theme, can store an arrow size of
    0.16 mm and an empty font name. Without these entries FreeCAD uses its own defaults,
    3.5 mm and osifont. A size or font chosen by the user stays.
    """
    path = "User parameter:BaseApp/Preferences/Mod/TechDraw/"
    sizes, labels = App.ParamGet(path + "Dimensions"), App.ParamGet(path + "Labels")
    if 0 < sizes.GetFloat("ArrowSize", 3.5) < .5:
        sizes.RemFloat("ArrowSize")
    if not labels.GetString("LabelFont", "osifont"):
        labels.RemString("LabelFont")


def make_readable(item):
    """The same for a dimension, balloon or table that already took over these values."""
    view = item.ViewObject
    if "Arrowsize" in view.PropertiesList and view.Arrowsize.Value < .5:
        view.Arrowsize = 3.5
    for owner in (view, item):
        if "Font" in owner.PropertiesList and not owner.Font:
            owner.Font = "osifont"


def end_change(doc, undo=False):
    """End a transaction. FreeCAD leaves one open in which nothing has changed."""
    doc.abortTransaction() if undo else doc.commitTransaction()
    if App.getActiveTransaction() is not None:
        App.closeActiveTransaction(undo)


def all_views(page):
    """Views of the model on a sheet, those inside projection groups included."""
    found = []
    for view in page.Views:
        for item in view.Views if view.isDerivedFrom("TechDraw::DrawProjGroup") else [view]:
            if item.isDerivedFrom("TechDraw::DrawViewPart") and item not in found:
                found.append(item)
    return found


# --- what to draw -------------------------------------------------------------
def is_assembly(obj):
    return obj.isDerivedFrom("Assembly::AssemblyObject")


def _shape(obj):
    try:
        shape = Part.getShape(obj)
    except Exception:  # not an object with a shape
        return None
    return shape if not shape.isNull() and shape.Faces else None


def _owner(obj):
    """The body of a feature; other objects stand for themselves."""
    if obj.isDerivedFrom("PartDesign::Body"):
        return obj
    for parent in obj.InList:
        if parent.isDerivedFrom("PartDesign::Body") and obj in parent.Group:
            return parent
    return obj


def _stands_alone(obj):
    """Not a part or a step of something else. A study, a robot or a drawing of it does not count,
    so this is not FreeCAD's RootObjects."""
    if obj.isDerivedFrom("App::Plane") or obj.getParentGeoFeatureGroup() is not None:
        return False
    return not any(p.isDerivedFrom("Part::Feature") or p.isDerivedFrom("App::Link")
                   for p in obj.InList)


def _sources():
    """The selected parts, else the only part or assembly there is."""
    doc = App.ActiveDocument
    if doc is None:
        return []
    chosen = []
    for obj in Gui.Selection.getSelection():
        obj = _owner(obj)
        if obj not in chosen and _shape(obj) is not None:
            chosen.append(obj)
    if chosen:
        return chosen
    roots = [o for o in doc.Objects if _stands_alone(o)]
    assemblies = [o for o in roots if is_assembly(o)]
    if len(assemblies) == 1:
        return assemblies
    solid = [o for o in roots if o.Visibility and _shape(o) is not None]
    return solid if len(solid) == 1 else []


def components(assembly):
    """Parts of an assembly by the object they show: [(object, [component, ...])]."""
    found = []
    for item in assembly.Group:
        if (item.isDerivedFrom("App::DocumentObjectGroup") or not item.Visibility
                or item.isDerivedFrom("App::Origin") or _shape(item) is None):
            continue
        source = item.getLinkedObject(True) or item
        for known, items in found:
            if known == source:
                items.append(item)
                break
        else:
            found.append((source, [item]))
    return found


# --- sheet ----------------------------------------------------------------------
def _template():
    """The template chosen in FreeCAD's preferences, else an A3 sheet."""
    chosen = App.ParamGet(
        "User parameter:BaseApp/Preferences/Mod/TechDraw/Files").GetString("TemplateFile")
    if chosen and os.path.isfile(chosen):
        return chosen
    folder = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "Templates")
    names = ["ISO/A3_Landscape_ISO5457_minimal.svg", "Default_Template_A4_Landscape.svg"]
    if Gui.getLocale() in ("German", "de"):
        names.insert(0, "ISO/localized/de/A3_Landscape_ISO7200_DE.svg")
    for name in names:
        if os.path.isfile(os.path.join(folder, name)):
            return os.path.join(folder, name)
    return ""


def scale_text(scale):
    return f"{scale:g} : 1" if scale >= 1 else f"1 : {1 / scale:g}"


def _fill_title(template, name, scale, assembly):
    texts = dict(template.EditableTexts)
    for key, value in texts.items():
        plain = key.lower().replace("-", "_").replace(" ", "_")
        if plain in ("title", "drawing_title", "drawingtitle", "fc_title"):
            texts[key] = name
        elif plain in ("scale", "fc_sc", "fc_scale"):
            texts[key] = scale_text(scale)
        elif value == "0 / 1":
            texts[key] = "1 / 1"
        elif value in ("A. Nemesis", "B. Hecate", "DN", "AAA",
                       "Stainless steel Mat.No. 1.4301"):
            texts[key] = " "  # FreeCAD's sample entries must not end up on a real drawing
        elif value == "Component Drawing" and assembly:
            texts[key] = "Assembly Drawing"
    template.EditableTexts = texts


def _extent(shapes, direction, across):
    """Width and height of the shapes seen from a direction."""
    turn = App.Rotation(across, direction.cross(across), direction, "ZXY").inverted()
    box = App.BoundBox()
    for shape in shapes:
        shape = shape.copy()
        shape.Placement = App.Placement(V(), turn) * shape.Placement
        box.add(shape.optimalBoundingBox(False) if len(shape.Faces) < 200 else shape.BoundBox)
    return box.XLength, box.YLength


def _arrange(sizes, scale, sheet, third, table):
    """Centers of front, top, side and isometric view on the sheet, or None if too large."""
    (w, h), (tw, th), (sw, sh), (iw, ih) = [(a * scale, b * scale) for a, b in sizes]
    left, edge = FRAME
    width, height = sheet[0] - left - edge, sheet[1] - 2 * edge
    block = (max(w, tw) + GAP + sw, max(h, sh) + GAP + th)
    beside = (block[0] + GAP + iw, max(block[1], ih))
    corner = (max(w, tw) + GAP + max(sw, iw), max(max(h, sh) + GAP + max(th, ih), block[1]))
    for size, below in ((beside, False), (corner, True)):
        dx, dy = width - size[0], height - size[1]
        if dx < GAP / 2 or dy < GAP / 2:
            continue
        x = left + max(min(dx / 2, 40), GAP / 2) + max(w, tw) / 2  # room for dimensions
        top = sheet[1] - edge - max(min(dy / 2, 25), GAP / 2)
        if third:
            row_top, row_front = top - th / 2, top - th - GAP - max(h, sh) / 2
        else:
            row_front, row_top = top - max(h, sh) / 2, top - max(h, sh) - GAP - th / 2
        column = x + max(w, tw) / 2 + GAP + sw / 2
        if below:
            iso = (x + max(w, tw) / 2 + GAP + max(sw, iw) / 2,
                   top - ih / 2 if third else top - max(h, sh) - GAP - ih / 2)
        else:
            iso = (column + sw / 2 + GAP + iw / 2, top - ih / 2)
        places = [((x, row_front), (w, h)), ((x, row_top), (tw, th)),
                  ((column, row_front), (sw, sh)), (iso, (iw, ih))]
        if all(cx + a / 2 < sheet[0] - TITLE[0] or cy - b / 2 > TITLE[1] + table
               for (cx, cy), (a, b) in places):
            return [center for center, _size in places]
    return None


def create():
    """Sheet with front, top, side and isometric view of the part or assembly."""
    sources = _sources()
    if not sources:
        message(tr("Select the part or assembly to draw first."))
        return None
    command("TechDraw_PageDefault")  # loads TechDraw
    repair_defaults()
    standard.use_line_standard()
    doc = App.ActiveDocument
    doc.openTransaction("Create drawing")
    try:
        page = _create(doc, sources)
    except Exception:
        end_change(doc, undo=True)
        raise
    end_change(doc)
    Gui.Selection.clearSelection()
    page.ViewObject.show()
    return page


def _create(doc, sources):
    name, assembly = sources[0].Label, is_assembly(sources[0])
    page = doc.addObject("TechDraw::DrawPage", "Drawing")
    page.Label = tr("Drawing") + " " + name
    template = doc.addObject("TechDraw::DrawSVGTemplate", "Template")
    template.Template = _template()
    page.Template = template
    sheet = (page.PageWidth, page.PageHeight)
    third = page.ProjectionType == "Third angle"

    shapes = [_shape(o) for o in sources]
    x, y, z = V(1, 0, 0), V(0, 1, 0), V(0, 0, 1)
    sizes = [_extent(shapes, -y, x), _extent(shapes, z, x), _extent(shapes, x, y),
             _extent(shapes, ISO, ISO_X)]
    table = min((len(components(sources[0])) + 1) * ROW + 5, sheet[1] / 3) if assembly else 0
    for scale in SCALES:
        places = _arrange(sizes, scale, sheet, third, table)
        if places:
            break
    else:
        places = [(sheet[0] / 3, sheet[1] / 2)] * 3 + [(sheet[0] * 2 / 3, sheet[1] / 2)]
    page.Scale = scale

    group = doc.addObject("TechDraw::DrawProjGroup", "Views")
    page.addView(group)
    group.Source = sources
    group.spacingX = group.spacingY = GAP
    group.addProjection("Front")
    group.Anchor.Direction = -y
    group.Anchor.RotationVector = group.Anchor.XDirection = x
    group.Anchor.recompute()
    group.addProjection("Top")
    group.addProjection("Right" if third else "Left")
    group.X, group.Y = places[0]

    iso = doc.addObject("TechDraw::DrawViewPart", "Isometric")
    page.addView(iso)
    iso.Label = tr("Isometric")
    iso.Source = sources
    iso.Direction, iso.XDirection = ISO, ISO_X
    iso.X, iso.Y = places[3]
    _fill_title(template, name, scale, assembly)
    for view in all_views(page):
        standard.style(view, page)
    doc.recompute()
    return page


# --- parts list and balloons ----------------------------------------------------
def _assembly_view(page):
    """The selected view of an assembly, else the isometric one, else any."""
    views = [v for v in all_views(page) if any(is_assembly(o) for o in v.Source)]
    for obj in Gui.Selection.getSelection():
        if obj in views:
            return obj
    slanted = [v for v in views if min(abs(c) for c in v.Direction) > .2]
    return (slanted or views or [None])[0]


def _facing(shape, direction, others):
    """A point of the shape that is seen from the direction, away from its edges."""
    faces = sorted(shape.Faces, key=lambda f: -f.Area)[:40]
    for steps in ((.5,), (.25, .75), (.1, .37, .63, .9)):
        for face in faces:
            u0, u1, v0, v1 = face.ParameterRange
            for s in steps:
                for t in steps:
                    u, v = u0 + (u1 - u0) * s, v0 + (v1 - v0) * t
                    if not face.isPartOfDomain(u, v):
                        continue
                    normal = face.normalAt(u, v)
                    if normal.dot(direction) < .15:
                        continue
                    point = face.valueAt(u, v)
                    start = point + direction * 1e-3
                    if not any(_hits(start, direction, other) for other in others):
                        return point
    return None


def _hits(start, direction, shape):
    box = shape.BoundBox
    if not box.isInside(start) and not box.intersect(start, direction):
        return False
    end = start + direction * (box.DiagonalLength + (box.Center - start).Length + 1)
    return shape.distToShape(Part.makeLine(start, end))[0] < 1e-7


def _numbers(sheet):
    """Item number by part name, from the rows of the parts list."""
    numbers, row = {}, 2
    while True:
        try:
            name = sheet.get(f"B{row}")
        except ValueError:  # past the last row
            return numbers
        numbers.setdefault(str(name), str(sheet.get(f"A{row}")))
        row += 1


def _fill_table(sheet, bom):
    """Own headings and widths; the rows point to FreeCAD's bill of materials."""
    rows = 1
    while bom.getContents(f"B{rows + 1}"):
        rows += 1
    if sheet.getContents(f"A{rows}") and not sheet.getContents(f"A{rows + 1}"):
        return rows
    sheet.clearAll()
    for column, title, width in COLUMNS:
        sheet.set(column + "1", "'" + tr(title))
        sheet.setColumnWidth(column, width)
        for row in range(2, rows + 1):
            sheet.set(f"{column}{row}", f"={bom.Name}.{column}{row}")
        for row in range(1, rows + 1):
            sheet.setAlignment(f"{column}{row}",
                               "left|vcenter" if column == "B" else "center|vcenter")
    return rows


def _table_view(page):
    for view in page.Views:
        if view.isDerivedFrom("TechDraw::DrawViewSpreadsheet") and view.Source is not None:
            for bom in view.Source.OutList:
                if bom.TypeId == "Assembly::BomObject":
                    return view, bom
    return None, None


def _place_table(page, view, rows):
    """Grows upward from the title block; moved sideways only by the user."""
    view.CellStart, view.CellEnd = "A1", f"C{rows}"
    view.Y = TITLE[1] - 3 + rows * 30 * PIXEL / 2


def parts_list():
    """Add the parts list and a balloon for each part, or bring them up to date."""
    page = active_page()
    view = _assembly_view(page) if page else None
    if view is None:
        message(tr("Open a drawing of an assembly first."))
        return
    assembly = [o for o in view.Source if is_assembly(o)][0]
    doc = page.Document
    doc.openTransaction("Create parts list")
    try:
        hidden = _parts_list(doc, page, view, assembly)
    except Exception:
        end_change(doc, undo=True)
        raise
    end_change(doc)
    if hidden:
        message(tr("Not visible in this view, so without a balloon:") + " " + ", ".join(hidden), 12000)


def _parts_list(doc, page, view, assembly):
    command("Assembly_CreateBom")  # loads the Assembly module
    import UtilsAssembly

    table, bom = _table_view(page)
    if table is None:
        bom = UtilsAssembly.getBomGroup(assembly).newObject("Assembly::BomObject", "PartsList")
        bom.columnsNames = ["Index", "Name", "Quantity"]
        bom.detailParts = bom.detailSubAssemblies = bom.onlyParts = False
        doc.recompute()
        sheet = doc.addObject("Spreadsheet::Sheet", "PartsTable")
        sheet.Label = tr("Parts List")
        sheet.Visibility = False
        table = doc.addObject("TechDraw::DrawViewSpreadsheet", "PartsTableView")
        page.addView(table)
        table.Label = tr("Parts List")
        table.Source = sheet
        make_readable(table)
        rows = _fill_table(sheet, bom)
        doc.recompute()
        table.X = page.PageWidth - 10 - WIDTH * PIXEL / 2
    else:
        bom.touch()
        doc.recompute()
        rows = _fill_table(table.Source, bom)
        doc.recompute()
    _place_table(page, table, rows)
    hidden = _balloons(doc, page, view, assembly, _numbers(table.Source))
    doc.recompute()
    return hidden


def _balloons(doc, page, view, assembly, numbers):
    parts = components(assembly)
    present = {}
    for item in list(page.Views):
        name = getattr(item, PART_PROPERTY, "")
        if name and name not in [source.Name for source, _items in parts]:
            page.removeView(item)
            doc.removeObject(item.Name)
        elif name:
            present[name] = item
    shapes = {item.Name: Part.getShape(assembly, item.Name + ".", transform=True)
              for _source, items in parts for item in items}
    hidden, new = [], []
    for source, items in parts:
        balloon = present.get(source.Name)
        seen_in = balloon.SourceView if balloon else view
        direction = V(seen_in.Direction).normalize()
        for item in items:
            point = _facing(shapes[item.Name], direction, list(shapes.values()))
            if point is not None:
                break
        else:
            if balloon is None:
                hidden.append(source.Label)
            continue
        at = seen_in.projectPoint(point) - seen_in.projectPoint(seen_in.getGeometricCenter())
        if balloon is None:
            balloon = doc.addObject("TechDraw::DrawViewBalloon", "Balloon")
            balloon.addProperty("App::PropertyString", PART_PROPERTY, "FeatureFlow", "", 4)
            setattr(balloon, PART_PROPERTY, source.Name)
            balloon.SourceView = view
            balloon.EndType = "Dot"
            standard.style(balloon, page)
            page.addView(balloon)
            new.append((balloon, at))
        balloon.OriginX, balloon.OriginY = at.x, at.y
        balloon.Text = _number(numbers, source, items)
    _line_up(view, new, [b for b in present.values() if b.SourceView == view])
    return hidden


def _number(numbers, source, items):
    return numbers.get(source.Label) or numbers.get(items[0].Label) or "?"


def _line_up(view, new, present):
    """New balloons in a column on each side of the view, in the order of their parts."""
    scale = view.getScale()
    half = max((abs(p.x) for p in view.getVisibleVertexes()), default=0) / scale
    step, x = 16 / scale, half + 20 / scale
    for side in (1, -1):
        group = sorted((n for n in new if (n[1].x >= 0) == (side > 0)), key=lambda n: -n[1].y)
        taken = [b.Y.Value for b in present if b.X.Value * side > 0]
        above = None
        for balloon, at in group:
            y = at.y + step / 2
            if above is not None:
                y = min(y, above - step)
            while any(abs(y - other) < step * .99 for other in taken):
                y -= step / 4
            balloon.X, balloon.Y = side * x, y
            above = y


def refresh_parts(page):
    """Rows and item numbers after a change of the assembly."""
    table, bom = _table_view(page)
    if table is None:
        return
    rows = _fill_table(table.Source, bom)
    if table.CellEnd != f"C{rows}":
        table.Source.recompute()
        _place_table(page, table, rows)
        table.recompute()
    numbers = _numbers(table.Source)
    for item in page.Views:
        name = getattr(item, PART_PROPERTY, "")
        source = page.Document.getObject(name) if name else None
        if source is not None:
            number = _number(numbers, source, [source])
            if number not in ("?", item.Text):
                item.Text = number
                item.recompute()
