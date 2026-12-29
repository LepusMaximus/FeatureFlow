# SPDX-License-Identifier: LGPL-2.1-or-later
"""Lines and lettering of a drawing after DIN EN ISO 128 and 3098.

Line group 0.5 with lettering 3.5 mm up to sheet size A2, and 0.7 with 5 mm above, as
FreeCAD's own LineGroup.csv recommends. Outlines are thick, all other lines half of that.
"""
import io
import os
import re
import zipfile

import FreeCAD as App

_LONG_DASH_DOT = 4  # line type 04 of ISO 128, also a center line in the ASME list
_NUMBER = re.compile(r'(<LineNumber value=")\d+(")')


def sizes(page):
    """Thick line, thin line and height of the lettering, in mm."""
    large = min(page.PageWidth, page.PageHeight) > 421
    return (.7, .35, 5) if large else (.5, .25, 3.5)


def style(item, page):
    """Give one view, dimension or balloon the line widths and lettering of the standard."""
    thick, thin, height = sizes(page)
    view = item.ViewObject
    if item.isDerivedFrom("TechDraw::DrawViewPart"):
        view.LineWidth, view.HiddenWidth, view.IsoWidth = thick, thin, thin
    elif item.TypeId in ("TechDraw::DrawViewDimension", "TechDraw::DrawViewBalloon"):
        view.LineWidth, view.Fontsize, view.Font = thin, height, "osifont"
        if "Arrowsize" in view.PropertiesList:
            view.Arrowsize = height
        if "StandardAndStyle" in view.PropertiesList:
            view.StandardAndStyle = "ISO Oriented"


def use_line_standard(again=False):
    """Choose ISO 128 for FreeCAD's dashed lines; once, so that a later choice stays."""
    own = App.ParamGet("User parameter:BaseApp/Preferences/Mod/FeatureFlow")
    if own.GetBool("LineStandardSet", False) and not again:
        return
    folder = os.path.join(App.getResourceDir(), "Mod", "TechDraw", "LineGroup")
    try:
        # FreeCAD stores the position in this list. A wrong one makes drawings unreadable.
        names = sorted(n for n in os.listdir(folder) if n.endswith(".LineDef.csv"))
    except OSError:
        return
    found = [i for i, name in enumerate(names) if name.startswith("ISO.128")]
    if found:
        App.ParamGet("User parameter:BaseApp/Preferences/Mod/TechDraw/Standards").SetInt(
            "LineStandard", found[0])
        own.SetBool("LineStandardSet", True)


def dash_dot(view, tags):
    """Make these cosmetic lines long-dashed dotted.

    FreeCAD's Python interface always creates them dashed and has no access to the line
    number, which is only found in the stored form of the property.
    """
    edges = [edge.Tag in tags for edge in view.CosmeticEdges]
    if not any(edges):
        return
    raw = bytes(view.dumpPropertyContent("CosmeticEdges", Compression=0))
    with zipfile.ZipFile(io.BytesIO(raw)) as stored:
        files = {name: stored.read(name) for name in stored.namelist()}
    head, *parts = files["Persistence.xml"].decode("utf-8").split("<CosmeticEdge ")
    if len(parts) != len(edges):
        return
    parts = [_NUMBER.sub(rf"\g<1>{_LONG_DASH_DOT}\2", part) if own else part
             for part, own in zip(parts, edges)]
    files["Persistence.xml"] = "<CosmeticEdge ".join([head, *parts]).encode("utf-8")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as stored:
        for name, content in files.items():
            stored.writestr(name, content)
    view.restorePropertyContent("CosmeticEdges", bytearray(out.getvalue()))
