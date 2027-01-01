# SPDX-License-Identifier: LGPL-2.1-or-later
"""FeatureFlow's own icons, drawn on a 64 x 64 grid with a few shared shapes.

Letters stand for theme colors, filled in by build_icons.py:
N outline, M muted outline, B blue (adds, result), C coral (removes), G green (relations),
Y amber (reference geometry). 1, 2, 3 after a letter: light, middle and dark face.
"""
from math import cos, pi, sin

ICONS = {}


def icon(names, *parts):
    for name in names.split():
        ICONS[name] = "".join(parts)


def p(d, color="N", width=4, dash="", fill="none", more=""):
    dash = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<path d="{d}" fill="{f"@{fill}@" if fill != "none" else fill}" stroke="@{color}@" '
            f'stroke-width="{width}"{dash}{more}/>')


def fill(d, color, more=""):
    """A filled face; the thin stroke of the same color rounds its corners."""
    return p(d, color, 2, fill=color, more=more)


def c(x, y, r, color="N", width=4, inside="none", dash=""):
    return p(f"M{x - r} {y}a{r} {r} 0 1 0 {2 * r} 0a{r} {r} 0 1 0 {-2 * r} 0z", color, width,
             dash, inside)


def dot(x, y, color="B", r=5):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="@{color}@"/>'


def dots(points, color="B", r=5):
    return "".join(dot(x, y, color, r) for x, y in points)


def rect(x, y, w, h, color="N", width=4, inside="none", r=3, dash=""):
    dash = f' stroke-dasharray="{dash}"' if dash else ""
    inside = f"@{inside}@" if inside != "none" else inside
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{inside}" '
            f'stroke="@{color}@" stroke-width="{width}"{dash}/>')


def arrow(x1, y1, x2, y2, color="N", width=4, head=9):
    """Line with a head at the second point."""
    length = ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5
    ux, uy = (x2 - x1) / length, (y2 - y1) / length
    a = (x2 - head * (ux * .8 - uy * .7), y2 - head * (uy * .8 + ux * .7))
    b = (x2 - head * (ux * .8 + uy * .7), y2 - head * (uy * .8 - ux * .7))
    return p(f"M{x1} {y1}L{x2} {y2}M{a[0]:.1f} {a[1]:.1f}L{x2} {y2}L{b[0]:.1f} {b[1]:.1f}",
             color, width)


def iso(x, y, z, ox=32, oy=34):
    """Isometric view; x to the lower right, y to the lower left, z up."""
    return f"{ox + (x - y) * .866:.1f} {oy + (x + y) * .5 - z:.1f}"


def face(points, color, **at):
    return fill("M" + "L".join(iso(*q, **at) for q in points) + "z", color)


def box(x, y, z, dx, dy, dz, color="N", **at):
    X, Y, Z = x + dx, y + dy, z + dz
    return (face([(x, y, Z), (X, y, Z), (X, Y, Z), (x, Y, Z)], color + "1", **at)
            + face([(x, Y, z), (X, Y, z), (X, Y, Z), (x, Y, Z)], color + "2", **at)
            + face([(X, y, z), (X, Y, z), (X, Y, Z), (X, y, Z)], color + "3", **at))


def cylinder(x, y, r, h, color="N", flat=.5):
    """Standing cylinder; (x, y) is the center of its bottom."""
    q = r * flat
    return (fill(f"M{x - r} {y - h}V{y}A{r} {q} 0 0 0 {x + r} {y}V{y - h}z", color + "2")
            + fill(f"M{x} {y + q}A{r} {q} 0 0 0 {x + r} {y}V{y - h}H{x}z", color + "3")
            + fill(f"M{x - r} {y - h}a{r} {q} 0 1 0 {2 * r} 0a{r} {q} 0 1 0 {-2 * r} 0z",
                   color + "1"))


def ellipse(x, y, a, b, color, inside="none", width=4):
    return p(f"M{x - a} {y}a{a} {b} 0 1 0 {2 * a} 0a{a} {b} 0 1 0 {-2 * a} 0z", color, width,
             fill=inside)


def plus(x=50, y=50, color="B"):
    return dot(x, y, color, 11) + f'<path d="M{x - 5} {y}h10M{x} {y - 5}v10" stroke="#ffffff" stroke-width="3.5"/>'


SHEET = p("M16 6h22l12 12v36a4 4 0 0 1-4 4H16a4 4 0 0 1-4-4V10a4 4 0 0 1 4-4z")
FOLD = p("M38 6v12h12", "N")
BLOCK = box(-14, -14, -12, 28, 28, 20)
PENCIL = fill("M36 50l3-10 15-15 7 7-15 15z", "B2")
PAGE = rect(6, 10, 52, 44)

# --- files and views --------------------------------------------------------
icon("document-new", SHEET, FOLD, plus())
icon("document-open", p("M8 50V16a4 4 0 0 1 4-4h12l6 7h18a4 4 0 0 1 4 4v5"),
     fill("M8 52l8-22h44l-8 22z", "B2"))
icon("folder", fill("M7 16a4 4 0 0 1 4-4h13l6 7h23a4 4 0 0 1 4 4v26a4 4 0 0 1-4 4H11a4 4 0 0 1-4-4z", "B3"),
     fill("M7 27h50v22a4 4 0 0 1-4 4H11a4 4 0 0 1-4-4z", "B2"))
icon("document-save", p("M12 8h32l12 12v32a4 4 0 0 1-4 4H12a4 4 0 0 1-4-4V12a4 4 0 0 1 4-4z"),
     fill("M20 36h24v19H20z", "B2"), p("M20 9v12h20V9"))
icon("edit-undo", p("M22 12L9 25l13 13M10 25h27a16 16 0 0 1 0 32H22", "B", 5))
icon("edit-redo", p("M42 12l13 13-13 13M54 25H27a16 16 0 0 0 0 32h15", "B", 5))
icon("view-refresh", p("M53 26A22 22 0 0 0 13 22M11 38a22 22 0 0 0 40 4", "B", 5),
     p("M12 9v14h14M52 55V41H38", "B", 5))
LENS = c(27, 27, 19) + p("M42 42l15 15", "N", 6)
icon("zoom-all", LENS, box(-7, -7, -6, 14, 14, 11, "B", ox=27, oy=28))
icon("zoom-selection", LENS, rect(18, 18, 18, 18, "B", 4, dash="5 4"))
icon("view-isometric view-axonometric", box(-19, -19, -16, 38, 38, 33, "B"))


def view_cube(marked):
    """Cube with the seen side in blue; the hidden ones shine through as an outline."""
    k = 19
    hidden = {"front": [(-k, k, -k), (k, k, -k), (k, k, k), (-k, k, k)],
              "right": [(k, -k, -k), (k, k, -k), (k, k, k), (k, -k, k)],
              "top": [(-k, -k, k), (k, -k, k), (k, k, k), (-k, k, k)],
              "rear": [(-k, -k, -k), (k, -k, -k), (k, -k, k), (-k, -k, k)],
              "left": [(-k, -k, -k), (-k, k, -k), (-k, k, k), (-k, -k, k)],
              "bottom": [(-k, -k, -k), (k, -k, -k), (k, k, -k), (-k, k, -k)]}
    edges = ("M" + "L".join(iso(*q) for q in [(-k, -k, k), (k, -k, k), (k, -k, -k), (k, k, -k),
             (-k, k, -k), (-k, k, k)]) + "zM" + iso(k, k, k) + "L" + iso(k, k, -k)
             + "M" + iso(k, k, k) + "L" + iso(-k, k, k) + "M" + iso(k, k, k) + "L" + iso(k, -k, k))
    return face(hidden[marked], "B2") + p(edges, "N", 3.5)


for side in ("front", "rear", "left", "right", "top", "bottom"):
    icon("view-" + side, view_cube(side))
icon("align-to-selection", face([(-20, -20, -10), (20, -20, -10), (20, 20, -10), (-20, 20, -10)], "B2"),
     arrow(32, 4, 32, 38, "N", 5, 11))
icon("Sketcher_ViewSketch", rect(8, 22, 36, 34), p("M16 46l9-14 11 10", "B"),
     arrow(58, 6, 40, 24, "B", 5, 11))
icon("DrawStyleAsIs", fill("M32 8a24 24 0 0 1 0 48z", "B2"), c(32, 32, 24))
icon("clear-selection", p("M12 8l34 20-15 5-7 15z", "N", 4, fill="N1"), p("M42 44l14 14M56 44L42 58", "C", 5))
icon("WhatsThis help-browser", c(32, 32, 24), p("M24 26a8 8 0 1 1 12 7c-3 2-4 3-4 7", "B", 5), dot(32, 48, "B", 3.5))
icon("umf-measurement", p("M6 42L42 6l16 16-36 36z", "N", 4),
     p("M16 32l6 6M24 24l9 9M32 16l6 6", "B"))
icon("VarSet", p("M18 10c-8 0-6 8-6 14s-5 8-5 8 5 2 5 8-2 14 6 14M46 10c8 0 6 8 6 14s5 8 5 8-5 2-5 8 2 14-6 14"),
     p("M24 24l16 18M40 24L24 42", "B", 5))
icon("Std_DependencyGraph", p("M32 18v12M32 30L16 44M32 30l16 14"), rect(22, 6, 20, 13, "B", 4, "B2"),
     rect(6, 44, 20, 13), rect(38, 44, 20, 13))
icon("Spreadsheet", fill("M8 12h48v11H8z", "G2"), rect(8, 11, 48, 43), p("M8 25h48M8 39h48M25 11v43", "N", 3.5))
icon("edit_OK", p("M10 34l15 15 29-33", "G", 8))
icon("edit_Cancel", p("M14 14l36 36M50 14L14 50", "C", 8))
GEAR = "M" + "L".join(
    f"{32 + r * cos(pi * (i + o) / 4):.1f} {32 + r * sin(pi * (i + o) / 4):.1f}"
    for i in range(8) for o, r in ((-.27, 19), (-.18, 27), (.18, 27), (.27, 19))) + "z"
icon("preferences-system", p(GEAR), c(32, 32, 8, "B"))

# --- features ---------------------------------------------------------------
icon("PartDesign_Body Tree_PartDesign_Body", box(-17, -17, -15, 34, 34, 14, "B"),
     box(-17, -17, 1, 17, 34, 15, "B"))
icon("Geofeaturegroup", box(-17, -17, -15, 34, 34, 30))
icon("PartDesign_Pad", box(-20, -20, -20, 40, 40, 6), box(-13, -13, -12, 26, 26, 18, "B"),
     arrow(32, 18, 32, 3, "B", 4.5, 9))
HOLE = face([(-10, -10, 8), (10, -10, 8), (10, 10, 8), (-10, 10, 8)], "C3")
icon("PartDesign_Pocket", box(-21, -21, -14, 42, 42, 20), HOLE.replace("C3", "C2"),
     face([(-10, -10, 7), (10, -10, 7), (10, -10, 1), (-4, -10, 1)], "C3"), arrow(32, 2, 32, 24, "C", 4.5, 9))
icon("PartDesign_Hole", box(-21, -21, -14, 42, 42, 20), ellipse(32, 27, 13, 7.5, "C2", "C2", 2),
     ellipse(32, 29, 7, 4, "C3", "C3", 2))


def turned(color):
    return (fill("M32 14C46 14 56 20 56 30S46 48 32 48z", color + "3")
            + fill("M32 14C18 14 8 20 8 30s10 18 24 18z", color + "2")
            + ellipse(32, 27, 24, 11, color + "1", color + "1", 2))


icon("PartDesign_Revolution", turned("B"), ellipse(32, 27, 8, 4, "B3", "B3", 2), p("M32 4v56", "N", 3.5, "7 5"),
     p("M14 53a26 10 0 0 0 30 2M44 48v8h-9", "N"))
icon("PartDesign_Groove", box(-21, -21, -14, 42, 42, 22), ellipse(32, 25, 15, 8, "C", "C2"),
     ellipse(32, 25, 5, 2.6, "N1", "N1", 3), p("M32 2v16", "N", 3.5, "6 4"))


def sweep(color):
    return (p("M14 50C14 26 28 40 32 24S42 10 50 12", color + "2", 15)
            + p("M12 46C12 24 26 36 30 21S40 6 49 8", color + "1", 5)
            + ellipse(14, 51, 7.5, 4.5, color + "3", color + "3", 2))


def loft(color):
    return (fill("M10 46L22 16h20l12 30-22 10z", color + "2") + fill("M32 56V22l10-6 12 30z", color + "3")
            + fill("M22 16l10-6 10 6-10 6z", color + "1"))


def helix(color):
    return "".join(p(f"M14 {y + 9}C14 {y - 1} 50 {y - 5} 50 {y + 4}", color + "3", 5)
                   + p(f"M50 {y + 4}C50 {y + 15} 14 {y + 13} 14 {y + 21}", color + "2", 7)
                   for y in (8, 20, 32))


for base, color in (("Additive", "B"), ("Subtractive", "C")):
    icon(f"PartDesign_{base}Pipe", sweep(color))
    icon(f"PartDesign_{base}Loft", loft(color))
    icon(f"PartDesign_{base}Helix", helix(color))
icon("PartDesign_Fillet Part_Fillet", p("M10 56V34a24 24 0 0 1 24-24h22", "N", 4, "6 5"),
     fill("M10 56V36A26 26 0 0 1 36 10h20v46z", "N1"), p("M10 38A28 28 0 0 1 38 10", "B", 7))
icon("PartDesign_Chamfer Part_Chamfer", fill("M10 56V34l24-24h22v46z", "N1"), p("M10 34l24-24", "B", 7))


def small(x, y, color):
    return box(-8, -8, -6, 16, 16, 13, color, ox=x, oy=y)


icon("PartDesign_LinearPattern", small(16, 40, "N"), small(34, 29, "B"), small(51, 18, "B"),
     arrow(24, 58, 56, 40, "N", 4))
icon("PartDesign_PolarPattern", c(32, 33, 20, "M", 3.5, dash="6 5"), small(32, 13, "N"), small(50, 44, "B"),
     small(14, 44, "B"))
icon("PartDesign_MultiTransform", small(16, 18, "N"), small(48, 18, "B"), small(16, 46, "B"), small(48, 46, "B"))
icon("PartDesign_Draft", fill("M8 54l10-40h28l10 40z", "N1"), fill("M46 14l10 40H46z", "B2"),
     p("M46 6v52", "N", 3.5, "6 5"))
icon("PartDesign_Thickness Part_Thickness", box(-20, -20, -16, 40, 40, 30),
     face([(-14, -14, 14), (14, -14, 14), (14, 14, 14), (-14, 14, 14)], "B3"),
     face([(-14, -14, 14), (14, -14, 14), (14, -14, 4), (-4, -14, 4)], "B1"))


def mirrored(a, b):
    return (fill("M24 14v36L6 50z", a) + fill("M40 14v36l18 0z", b) + p("M32 6v52", "N", 3.5, "7 5"))


icon("PartDesign_Mirrored Part_Mirror", mirrored("N2", "B2"))
icon("PartDesign_Boolean Part_Booleans Part_Fuse", c(23, 32, 16, "N2", 2, "N2"), c(41, 32, 16, "B2", 2, "B2"),
     fill("M32 18.8a16 16 0 0 1 0 26.4a16 16 0 0 1 0-26.4z", "B3"))
icon("Part_Cut", c(41, 32, 16, "C", 4, dash="6 5"), fill("M32 18.8a16 16 0 1 0 0 26.4a16 16 0 0 1 0-26.4z", "B2"))
icon("Part_Common", c(23, 32, 16), c(41, 32, 16), fill("M32 18.8a16 16 0 0 1 0 26.4a16 16 0 0 1 0-26.4z", "B2"))
icon("PartDesign_Plane Std_Plane", face([(-24, -16, 0), (24, -16, 0), (24, 16, 0), (-24, 16, 0)], "Y1"),
     p("M" + "L".join(iso(*q) for q in [(-24, -16, 0), (24, -16, 0), (24, 16, 0), (-24, 16, 0)]) + "z", "Y"))
icon("PartDesign_Line Std_Axis", p("M8 56L56 8", "Y", 5, "14 6 3 6"))
icon("PartDesign_Point Std_Point", p("M32 10v44M10 32h44", "M", 3.5), dot(32, 32, "Y", 9))
icon("PartDesign_CoordinateSystem Std_CoordinateSystem", arrow(28, 38, 28, 6, "B", 5, 10),
     arrow(28, 38, 58, 50, "C", 5, 10), arrow(28, 38, 6, 54, "G", 5, 10), dot(28, 38, "N", 5))
icon("PartDesign_SubShapeBinder", BLOCK, face([(-14, -14, 8), (14, -14, 8), (14, 14, 8), (-14, 14, 8)], "G2"),
     p("M44 50h12M50 44v12", "G", 5))
icon("PartDesign_Clone", small(20, 24, "N"), box(-13, -13, -10, 26, 26, 21, "B", ox=40, oy=40))

# --- sketch -----------------------------------------------------------------
FRAME = p("M44 56H12a4 4 0 0 1-4-4V12a4 4 0 0 1 4-4h40a4 4 0 0 1 4 4v10")
icon("Sketcher_NewSketch Sketcher_Sketch Sketcher_EditSketch", FRAME, p("M17 40V18h22", "B"), dot(17, 40), dot(39, 18), dot(17, 18),
     PENCIL)
icon("Sketcher_MapSketch", face([(-22, -22, -8), (22, -22, -8), (22, 22, -8), (-22, 22, -8)], "N1"),
     rect(20, 8, 24, 18, "B"), arrow(32, 28, 32, 42, "B", 4, 8))
icon("Sketcher_LeaveSketch", p("M24 30H12v26h40V30H40", "N", 5), arrow(32, 44, 32, 7, "B", 6, 14))
icon("Sketcher_ViewSection", rect(8, 14, 36, 42), fill("M8 36h36v20H8z", "B2"), p("M4 36h56", "C", 4, "7 5"))
icon("Sketcher_CreatePolyline", p("M10 50l14-32 16 20 14-26"), dots([(10, 50), (24, 18), (40, 38), (54, 12)]))
icon("Sketcher_CreateLine", p("M12 52L52 12"), dots([(12, 52), (52, 12)], r=6))
icon("Sketcher_CreateRectangle", rect(10, 16, 44, 32, r=0), dots([(10, 48), (54, 16)], r=6))
icon("Sketcher_CreateRectangle_Center", rect(10, 16, 44, 32, r=0), dots([(32, 32), (54, 16)], r=6))
icon("Sketcher_CreateCircle", c(32, 32, 22), dots([(32, 32), (54, 32)]))
icon("Sketcher_Create3PointCircle", c(32, 32, 22), dots([(32, 10), (13, 43), (51, 43)], r=6))
icon("Sketcher_CreateArc", p("M54 48A38 38 0 0 0 16 10"), p("M16 48V10M16 48h38", "M", 3, "5 5"),
     dots([(16, 48), (16, 10), (54, 48)]))
icon("Sketcher_Create3PointArc", p("M8 46a24 24 0 0 1 48 0"), dots([(8, 46), (32, 22), (56, 46)], r=6))
icon("Sketcher_CreateSlot", rect(6, 19, 52, 26, r=13), dots([(19, 32), (45, 32)]))
icon("Sketcher_CreateBSpline", p("M8 46C16 6 32 10 32 32s16 26 24-14"), dots([(8, 46), (32, 32), (56, 18)]))
HEX = "M" + "L".join(f"{32 + 23 * cos(pi * i / 3):.1f} {32 + 23 * sin(pi * i / 3):.1f}" for i in range(6)) + "z"
icon("Sketcher_CreateRegularPolygon", p(HEX), dots([(32, 32), (55, 32)]))
icon("Sketcher_CreatePoint", dot(32, 32, "B", 9))
icon("Sketcher_CreateFillet", p("M12 56V38M38 12h18"), p("M12 38a26 26 0 0 1 26-26", "B", 5), p("M12 26V12h14", "M", 3, "5 5"))
icon("Sketcher_CreateChamfer", p("M12 56V36M36 12h20"), p("M12 36l24-24", "B", 5), p("M12 26V12h14", "M", 3, "5 5"))
icon("Sketcher_Trimming", p("M32 6v52"), p("M6 32h26"), p("M34 32h24", "C", 4, "6 5"), p("M44 12l12 12M56 12L44 24", "C"))
icon("Sketcher_Extend", p("M54 6v52"), p("M6 32h20"), arrow(28, 32, 51, 32, "B", 5, 11))
icon("Sketcher_Split", p("M6 46L26 34M38 28l20-12"), dots([(27, 33.5), (37, 28.5)]), p("M25 16l14 30", "C", 4))
icon("Sketcher_Projection", box(-16, -16, 0, 32, 32, 12, oy=26),
     p("M" + "L".join(iso(*q, oy=26) for q in [(-16, 16, -16), (16, 16, -16), (16, -16, -16)]), "B", 5),
     p("M32 44v8M10 34v3M54 34v3", "B", 3.5))
icon("Sketcher_Offset", p("M20 56V32a12 12 0 0 1 12-12h24"), p("M8 56V30A22 22 0 0 1 30 8h26", "B"))
icon("Sketcher_Symmetry", p("M24 14L8 50h16z", "N"), p("M40 14l16 36H40z", "B"), p("M32 6v52", "M", 3.5, "7 5"))
icon("Sketcher_ToggleConstruction", p("M8 40L40 8", "N", 5), p("M22 56l34-34", "B", 5, "8 7"))
icon("Constraint_Dimension Constraint_Length TechDraw_Dimension Constraint_Distance",
     p("M8 12v40M56 12v40"), p("M14 32h36M21 24l-8 8 8 8M43 24l8 8-8 8", "B", 4.5))
icon("Constraint_HorizontalDistance", p("M10 8v34M54 8v34", "M"), p("M14 50h36M21 43l-8 7 8 7M43 43l8 7-8 7", "B", 4.5))
icon("Constraint_VerticalDistance", p("M22 10h34M22 54h34", "M"), p("M14 14v36M7 21l7-8 7 8M7 43l7 8 7-8", "B", 4.5))
icon("Constraint_Radius", c(32, 32, 23), arrow(32, 32, 48, 16, "B", 4.5, 10), dot(32, 32))
icon("Constraint_Diameter", c(32, 32, 23), p("M17 47l30-30M17 36v11h11M36 17h11v11", "B", 4.5))
icon("Constraint_InternalAngle Constraint_Angle Assembly_CreateJointAngle", p("M54 52H10L40 10"), p("M34 52a25 25 0 0 0-9-20", "B", 5))

# --- relations --------------------------------------------------------------
icon("Constraint_Horizontal", p("M8 32h48", "G", 6), p("M14 46h36", "M", 3, "5 5"))
icon("Constraint_Vertical", p("M32 8v48", "G", 6), p("M46 14v36", "M", 3, "5 5"))
icon("Constraint_HorVer Constraint_Auto", p("M14 8v42h42", "G", 6))
icon("Constraint_Parallel Assembly_CreateJointParallel", p("M12 50L36 12M28 52l24-38", "G", 6))
icon("Constraint_Perpendicular Assembly_CreateJointPerpendicular", p("M32 10v42M10 52h44", "G", 6), p("M32 40h12v12", "M", 3.5))
icon("Constraint_Tangent", c(36, 38, 17), p("M6 40L42 8", "G", 6))
icon("Constraint_Concentric", c(32, 32, 23), c(32, 32, 11, "G", 5), dot(32, 32, "G", 3.5))
icon("Constraint_EqualLength", p("M12 24h40M12 40h40", "G", 7))
icon("Constraint_Symmetric", p("M32 8v48", "M", 4, "7 5"), p("M22 20L10 32l12 12M42 20l12 12-12 12", "G", 6))
icon("Constraint_PointOnPoint Constraint_Coincident", p("M8 52l24-20 24 20"), dot(32, 32, "G", 9))
icon("Constraint_PointOnObject", p("M6 48C20 48 32 40 58 14"), dot(33, 38, "G", 9))
icon("Constraint_Block Constraint_Lock", rect(14, 28, 36, 28, "G", 4, "G2", 5), p("M22 27v-7a10 10 0 0 1 20 0v7", "N", 5))

# --- surfaces and checks ----------------------------------------------------
icon("Part_Extrude", fill("M10 34c8-12 14 6 22-2s12-10 22-4v24c-10-6-14-4-22 4s-14-10-22 2z", "B2"),
     arrow(32, 24, 32, 4, "N", 4, 9))
icon("Part_Revolve", fill("M32 12c18 0 22 10 14 20s-4 20 6 22c-10 6-20 4-20 4z", "B2"),
     fill("M32 12c-18 0-22 10-14 20s4 20-6 22c10 6 20 4 20 4z", "B1"), p("M32 4v56", "N", 3.5, "7 5"))
icon("Part_Sweep", fill("M8 40c12-2 14-28 30-28l18 10c-16 0-18 28-30 32z", "B2"), p("M8 40l18 14", "N", 5))
icon("Part_Loft", fill("M10 14c12 8 32 8 44 0L46 52c-8 5-20 5-28 0z", "B2"), p("M10 14c12 8 32 8 44 0M18 52c8 5 20 5 28 0", "N"))
PATCH = "M8 44C14 26 14 20 20 12c12 6 22 4 36 0-4 14-6 24-6 40-14-6-28-8-42-8z"
icon("Surface_GeomFillSurface", fill(PATCH, "B2"), p(PATCH, "N"))
icon("Surface_Filling", fill(PATCH, "B1"), p(PATCH, "N", 4, "7 5"), dots([(30, 30)], "B3", 6))
icon("Surface_ExtendFace", fill("M8 20l24-6v36L8 54z", "N1"), p("M32 14l22-5v36l-22 5z", "B", 4, "6 5"), arrow(24, 34, 52, 27, "B", 4.5, 9))
icon("Part_Offset", fill("M8 48c14-10 34-10 48 0v8c-14-10-34-10-48 0z", "N2"), p("M8 24c14-10 34-10 48 0", "B", 7),
     p("M32 38V24", "M", 3.5, "4 4"))
icon("Part_Shapebuilder", fill("M6 18l22-8v40L6 56z", "N1"), fill("M36 10l22 8v38l-22-6z", "B2"),
     p("M28 20h8M28 32h8M28 44h8", "N"))
icon("Part_SectionCut Std_ViewSection", box(-19, -19, -16, 19, 38, 32), face([(0, -19, -16), (0, 19, -16), (0, 19, 16), (0, -19, 16)], "C2"),
     p("M" + "L".join(iso(*q) for q in [(6, -25, 20), (6, 25, 20), (6, 25, -20)]), "C", 3, "6 4"))
icon("Part_CheckGeometry", box(-18, -18, -12, 36, 36, 28, ox=28, oy=30), dot(48, 48, "G", 13),
     '<path d="M42 48l4.5 5 8-9" stroke="#ffffff" stroke-width="4" fill="none"/>')

# --- assembly ---------------------------------------------------------------
PAIR = box(-13, -13, -11, 26, 26, 14, oy=44) + box(-9, -9, 0, 18, 18, 14, "B", oy=38)
icon("Geoassembly AssemblyWorkbench", box(-20, -20, -13, 40, 40, 12, oy=40), box(-15, -4, 0, 16, 16, 20, "B", oy=38),
     box(3, -14, 0, 12, 12, 10, "Y", oy=38))
icon("Assembly_InsertLink", box(-16, -16, -13, 32, 32, 26, ox=28, oy=30), plus(50, 48))
icon("Assembly_SolveAssembly", p(GEAR), p("M22 33l8 8 13-16", "G", 5))
icon("Assembly_ExplodedView", box(-14, -14, -8, 28, 28, 8, oy=50), box(-14, -14, -6, 28, 28, 8, "B", oy=20),
     p("M32 33v10", "M", 3.5, "4 4"))
icon("Assembly_CreateSimulation", c(32, 32, 24), fill("M26 21l18 11-18 11z", "B2"))
LIST = p("M26 20h18M26 32h18M26 44h18", "N", 4)
icon("Assembly_BillOfMaterials", rect(8, 7, 48, 50), LIST, dots([(17, 20), (17, 32), (17, 44)], r=3.5))
icon("Assembly_ToggleGrounded", box(-13, -13, -8, 26, 26, 20, "N", oy=24), p("M12 48h40M18 48l-6 9M30 48l-6 9M42 48l-6 9M52 48l-5 9", "G", 4))
icon("Assembly_CreateJointFixed", p("M27 37l10-10", "G", 5),
     p("M30 20l7-7a10 10 0 0 1 14 14l-7 7M34 44l-7 7a10 10 0 0 1-14-14l7-7", "N", 6))
icon("Assembly_CreateJointRevolute", cylinder(32, 50, 11, 34, "B"), p("M10 24a22 9 0 0 0 40 6M52 20v11H41", "N"))
icon("Assembly_CreateJointCylindrical", cylinder(32, 54, 10, 26, "B"), arrow(32, 22, 32, 4, "N", 4, 8),
     p("M12 34a21 8 0 0 0 36 6M50 31v10H40", "N"))
icon("Assembly_CreateJointSlider", rect(6, 40, 52, 12, "N", 4, "N1"), rect(20, 22, 24, 18, "B", 2, "B2"),
     p("M10 12h44M17 6l-7 6 7 6M47 6l7 6-7 6", "N"))
icon("Assembly_CreateJointBall", p("M12 34a20 20 0 0 0 40 0z", "N", 4, fill="N1"), c(32, 25, 14, "B2", 2, "B2"),
     p("M32 56v4", "N", 6))
icon("Assembly_CreateJointDistance", rect(6, 14, 10, 36, "N2", 2, "N2"), rect(48, 14, 10, 36, "N2", 2, "N2"),
     p("M21 32h22M27 26l-6 6 6 6M37 26l6 6-6 6", "B"))
icon("Assembly_CreateJointRackPinion", p("M4 56h56v-9h-6l-3-7-4 7h-7l-3-7-4 7h-7l-3-7-4 7h-7l-3-7-3 7H4z", "N", 3, fill="N1"),
     c(32, 21, 15, "B", 5, dash="6 3.4"), c(32, 21, 6, "B"))
icon("Assembly_CreateJointScrew", rect(18, 6, 28, 12, "B2", 2, "B2"), fill("M25 18h14v34l-7 8-7-8z", "N2"),
     p("M22 28l20-6M22 38l20-6M22 48l20-6", "N", 3.5))
icon("Assembly_CreateJointGears", c(22, 38, 14, "N", 5, dash="6 3"), c(22, 38, 5), c(46, 20, 10, "B", 5, dash="5 2.9"),
     dot(46, 20, "B", 3.5))

# --- drawings ---------------------------------------------------------------
icon("actions/TechDraw_PageDefault", PAGE, p("M36 54V42h22", "N", 3.5), plus(20, 26))
icon("actions/TechDraw_View", PAGE, box(-11, -11, -9, 22, 22, 18, "B", oy=32))
icon("actions/TechDraw_ProjectionGroup", PAGE, rect(14, 17, 15, 12, "B", 3.5, r=1), rect(36, 17, 14, 12, "B", 3.5, r=1),
     rect(14, 36, 15, 11, "B", 3.5, r=1))
icon("actions/TechDraw_SectionView", rect(10, 16, 44, 32), p("M14 44l24-24M26 46l26-26M40 46l12-12", "B", 3.5), p("M4 8v48M60 8v48", "C", 4, "9 5 2 5"))
icon("actions/TechDraw_DetailView", rect(6, 18, 28, 32), c(40, 24, 17, "B"), p("M34 30l12-12M40 34l10-10", "N", 3.5))
icon("actions/TechDraw_BrokenView", p("M26 18H8v28h18M38 18h18v28H38"), p("M28 10l-5 12 7 10-7 10 5 12M39 10l-5 12 7 10-7 10 5 12", "C", 3.5))
icon("actions/TechDraw_RichTextAnnotation actions/TechDraw_Annotation", p("M14 18v-6h36v6M32 12v40M24 52h16", "B", 5))
icon("TechDraw_Balloon", c(40, 22, 15, "B"), p("M29 33L10 54M10 42v12h12"), p("M37 17l4-2v14", "N", 3.5))
icon("actions/TechDraw_SurfaceFinishSymbols", p("M6 32l14 22L44 8h14", "N", 4.5), p("M14 32h17", "B", 4.5))
icon("actions/TechDraw_WeldSymbol", p("M6 54l14-20h38", "N", 4.5), fill("M32 32V14l18 18z", "B2"))
icon("actions/TechDraw_Hatch actions/TechDraw_GeometricHatch", p("M12 30L30 12M12 48l36-36M20 54l34-34M38 54l16-16", "B", 3.5), rect(10, 10, 44, 44))
icon("actions/TechDraw_FaceCenterLine", rect(8, 16, 48, 32), p("M2 32h60", "B", 4, "12 5 3 5"))
icon("actions/TechDraw_ExportPageDXF FeatureFlow_ExportDXF", SHEET, FOLD, arrow(24, 40, 56, 40, "B", 5, 11))
# Sheet metal
icon("FeatureFlow_Sheet_install", rect(8, 38, 48, 18, "N", 4), arrow(32, 6, 32, 32, "B", 6, 12))
icon("FeatureFlow_Sheet_base", box(-20, -16, -3, 40, 32, 5, "B", ox=32, oy=32))
icon("FeatureFlow_Sheet_profile", p("M10 12v38a4 4 0 0 0 4 4h36a4 4 0 0 0 4-4V24", "N", 8), p("M10 12v38a4 4 0 0 0 4 4h36", "B", 8))
icon("FeatureFlow_Sheet_convert", box(-11, -11, -8, 22, 22, 18, "N", ox=20, oy=20), p("M34 58h20a4 4 0 0 0 4-4V32", "B", 6), arrow(34, 34, 46, 46, "G", 4, 8))
icon("FeatureFlow_Sheet_flange", p("M6 52h34", "N", 7), p("M40 52a8 8 0 0 0 8-8V14", "B", 7))
icon("FeatureFlow_Sheet_extend", p("M6 36h28", "N", 8), p("M34 36h10", "B", 8), arrow(38, 20, 58, 20, "B", 4, 9))
icon("FeatureFlow_Sheet_hem", p("M6 48h38", "N", 7), p("M44 48a9 9 0 0 0 0-18H24", "B", 7))
icon("FeatureFlow_Sheet_tab", fill("M6 24h30v34H6z", "N2"), fill("M36 32h22v18H36z", "B2"))
icon("FeatureFlow_Sheet_fold", fill("M6 24l26 0 0 32-26 0z", "N2"), fill("M32 24L54 8v32L32 56z", "B2"), p("M32 16v46", "C", 3.5, "6 5"))
icon("FeatureFlow_Sheet_cut", fill("M6 12h52v40H6z", "N2"), rect(20, 22, 24, 20, "C", 4, "C2", 4))
icon("FeatureFlow_Sheet_wrap", fill("M6 24h26v32H6z", "N2"), fill("M32 24L54 8v32L32 56z", "N3"), fill("M20 34h12l10-7v12l-10 7H20z", "C2"))
icon("FeatureFlow_Sheet_form", p("M6 48h12c8 0 6-16 14-16s6 16 14 16h12", "N", 6), arrow(32, 4, 32, 22, "B", 5, 10))
icon("FeatureFlow_Sheet_corner", fill("M24 24h34v34H24z", "N2"), p("M24 6v14M6 24h14", "N", 6), c(24, 24, 9, "C", 4, "C1"))
icon("FeatureFlow_Sheet_relief", fill("M8 8h48v48H8z", "N2"), fill("M8 8h20v20H8z", "C2"))
icon("FeatureFlow_Sheet_rip", p("M8 8v42M14 56h42", "N", 7), p("M22 42L44 20M36 18h10v10", "C", 4))
icon("FeatureFlow_Sheet_round", p("M10 8v24", "N", 7), p("M32 54h24", "N", 7), p("M10 32a22 22 0 0 0 22 22", "B", 7))
icon("FeatureFlow_Sheet_flat", rect(6, 16, 52, 32, "N", 4, "B1"), p("M20 16v32M44 16v32", "B3", 3.5, "6 5"))
icon("FeatureFlow_Sheet_kfactor", p("M8 14v24a18 18 0 0 0 18 18h30", "N", 4), p("M28 14v18a6 6 0 0 0 6 6h22", "N", 4), p("M18 14v22a12 12 0 0 0 12 12h26", "B", 3.5, "6 5"))
icon("FeatureFlow_Sheet_dxf", rect(4, 10, 34, 26, "N", 4), p("M14 10v26M28 10v26", "B", 3, "5 4"), arrow(30, 50, 58, 50, "B", 5, 11))

# Robots
ARM = p("M14 52V34L30 14L48 24", "N", 7)
JOINTS = c(14, 34, 5, "B", 4, "B1") + c(30, 14, 5, "B", 4, "B1")
icon("FeatureFlow_Robot_new", ARM, JOINTS, p("M4 57h20", "N", 6), p("M48 24v10M42 34h12M42 34v8M54 34v8", "N", 4))
icon("FeatureFlow_Robot_setup", ARM, JOINTS, p("M4 57h20", "N", 6), p("M34 40h26M34 54h26", "N", 4), dots([(42, 40), (52, 54)], "B", 5))
icon("FeatureFlow_Robot_scara", p("M10 57h20", "N", 6), p("M20 54V24", "N", 9), p("M20 20h22", "B", 9), p("M40 12h12", "N", 8), p("M52 8v36", "N", 4), p("M46 44h12M46 44v8M58 44v8", "N", 4))
icon("FeatureFlow_Robot_five", p("M4 57h24", "N", 6), p("M16 54V36L30 14L48 22", "N", 7), c(16, 36, 5, "B", 4, "B1"), c(30, 14, 5, "B", 4, "B1"), p("M48 22v12M42 34h12M42 34v8M54 34v8", "N", 4))
icon("FeatureFlow_Robot_six", p("M4 57h24", "N", 6), p("M16 54V38L22 14H46", "N", 7), c(16, 38, 5, "B", 4, "B1"), c(22, 14, 5, "B", 4, "B1"), c(48, 14, 4, "B", 4, "B1"), p("M48 20v14M42 34h12M42 34v8M54 34v8", "N", 4))
icon("FeatureFlow_Robot_ptp", p("M10 50C10 20 30 8 52 16", "Y", 5, "8 6"), dot(10, 50, "N", 6), dot(53, 16, "B", 7))
icon("FeatureFlow_Robot_lin", p("M10 50L53 16", "B", 5), dot(10, 50, "N", 6), dot(53, 16, "B", 7))
icon("FeatureFlow_Robot_circ", p("M8 46A25 25 0 0 1 56 46", "B", 5), dot(8, 46, "N", 6), dot(32, 27, "Y", 5), dot(56, 46, "B", 7))
icon("FeatureFlow_Robot_camera", p("M32 4v8", "N", 6), rect(12, 12, 40, 26, "N", 5, "none", 4), c(32, 25, 7, "B", 4, "B1"), p("M22 44L12 58M42 44L52 58", "Y", 4, "6 5"))
icon("FeatureFlow_Robot_photo", p("M8 20h12l5-8h14l5 8h12v32H8z", "N", 5), c(32, 35, 10, "B", 5, "B1"))
icon("FeatureFlow_Robot_wait", c(32, 34, 22, "N", 5), p("M32 20v14l9 6", "B", 5), p("M25 6h14", "N", 5))
icon("FeatureFlow_Robot_close", p("M32 6v12M18 18h28", "N", 6), p("M18 18v14l6 6v12M46 18v14l-6 6v12", "N", 5), rect(27, 40, 10, 12, "B", 3, "B1", 2))
icon("FeatureFlow_Robot_open", p("M32 6v12M10 18h44", "N", 6), p("M10 18v16l5 6v12M54 18v16l-5 6v12", "N", 5), rect(26, 46, 12, 12, "B", 3, "B1", 2))
icon("FeatureFlow_Robot_drag", p("M10 57h20", "N", 6), p("M20 54V34L44 18", "N", 8), c(20, 34, 6, "B", 4, "B1"), p("M36 50A26 26 0 0 0 46 34M34 42v9h9", "Y", 5))
BELT = p("M14 44h36a7 7 0 0 1 0 14h-36a7 7 0 0 1 0-14z", "N", 5)
icon("FeatureFlow_Robot_vision", rect(6, 8, 52, 40, "N", 5, "none", 3), p("M20 20L46 16L48 32L22 36z", "G", 4), dots([(20, 20), (46, 16), (48, 32), (22, 36)], "Y", 3.5), p("M14 57h8M28 57h8M42 57h8", "B", 5))
icon("FeatureFlow_Robot_piece", box(-16, -9, -4, 32, 18, 8, "B", ox=32, oy=32))
icon("FeatureFlow_Robot_belt", BELT, dots([(14, 51), (32, 51), (50, 51)], "N", 2.5), rect(14, 24, 20, 14, "B", 4, "B1", 2), p("M42 30h14M50 24l6 6l-6 6", "Y", 4))
icon("FeatureFlow_Robot_light", rect(6, 20, 10, 20, "N", 5, "none", 2), rect(48, 20, 10, 20, "N", 5, "none", 2), p("M11 42v14M53 42v14", "N", 5), p("M20 30h24", "C", 5, "6 4"))
icon("FeatureFlow_Robot_stand", p("M52 58V8H26", "N", 6), rect(16, 14, 20, 14, "N", 5, "none", 2), c(26, 32, 4, "B", 4, "B1"), p("M22 38L12 56M30 38L40 56", "Y", 4, "6 5"))
icon("FeatureFlow_Robot_carrier", p("M6 46h52v8H6z", "N", 5), rect(14, 34, 36, 9, "B", 4, "B1", 2), rect(14, 22, 36, 9, "B", 4, "B1", 2))
icon("FeatureFlow_Robot_cover", p("M8 42V16h40v26", "N", 6), p("M4 52h56", "N", 6), rect(40, 36, 16, 10, "B", 4, "B1", 2))
icon("FeatureFlow_Robot_library", p("M8 12h14v44H8zM26 12h12v44H26z", "N", 5), p("M41 15l10-3l9 41l-10 3z", "B", 4, "B1"), p("M13 22h4M31 22h2", "Y", 4))
icon("FeatureFlow_Robot_table", c(32, 32, 25, "N", 5), dots([(46.5, 32), (39.2, 44.6), (24.8, 44.6), (17.5, 32), (24.8, 19.4)], "B", 5), dots([(39.2, 19.4)], "Y", 5))
icon("FeatureFlow_Robot_bush", p("M8 42v8c0 5 11 9 24 9s24-4 24-9v-8M8 42c0-5 11-9 24-9s24 4 24 9c0 5-11 9-24 9s-24-4-24-9z", "N", 5), p("M19 40V16c0-3 6-6 13-6s13 3 13 6v24c0 3-6 5-13 5s-13-2-13-5z", "B", 4, "B1"), c(32, 16, 4, "Y", 2, "Y"))
icon("FeatureFlow_Robot_resize", rect(8, 8, 34, 26, "N", 5, "none", 2), p("M8 46h34M14 40l-6 6l6 6M36 40l6 6l-6 6", "B", 4), p("M54 8v26M48 14l6-6l6 6M48 28l6 6l6-6", "B", 4))
icon("FeatureFlow_Robot_run", fill("M16 8L54 32L16 56z", "G2"))
icon("FeatureFlow_Robot_home", p("M8 32L32 10L56 32", "B", 6), p("M16 30v24h32V30", "N", 5), rect(27, 38, 10, 16, "N", 4))

# --- FeatureFlow's own commands ---------------------------------------------
icon("FeatureFlow_Mate", p("M44 18L24 38a6 6 0 0 0 9 9l19-19A13 13 0 0 0 33 10L13 30a19 19 0 0 0 27 27l12-12", "B", 5))
icon("FeatureFlow_Drawing", PAGE, box(-8, -8, -7, 16, 16, 13, "B", ox=26, oy=30), p("M36 54V42h22", "N", 3.5))
icon("FeatureFlow_ModelItems", box(-10, -10, -8, 20, 20, 14, "N", ox=32, oy=24), p("M8 44v14M56 44v14", "N", 3.5), arrow(32, 51, 10, 51, "B", 4.5, 9), arrow(32, 51, 54, 51, "B", 4.5, 9))
icon("FeatureFlow_Ordinate TechDraw_ExtensionCreateHorizCoordDimension", rect(8, 6, 48, 20, "N", 3.5), p("M10 30v24M30 30v24M44 30v8l9 8v8", "B", 4))
icon("FeatureFlow_Baseline TechDraw_ExtensionCreateVertCoordDimension", p("M10 6v52M34 6v16M54 6v34", "N", 3.5), arrow(12, 20, 32, 20, "B", 4, 8), arrow(12, 38, 52, 38, "B", 4, 8))
icon("FeatureFlow_ArrangeDimensions", p("M8 10h48", "N", 5), arrow(32, 26, 12, 26, "B", 4, 8), arrow(32, 26, 52, 26, "B", 4, 8), arrow(32, 40, 12, 40, "B", 4, 8), arrow(32, 40, 52, 40, "B", 4, 8), arrow(32, 54, 12, 54, "B", 4, 8), arrow(32, 54, 52, 54, "B", 4, 8))
icon("FeatureFlow_InterruptLines", p("M6 32h52", "N", 4.5), p("M32 6v16M32 42v16", "B", 4.5))
icon("FeatureFlow_CenterLines", c(32, 32, 15, "N"), p("M32 6v15M32 26v12M32 43v15M6 32h15M26 32h12M43 32h15", "B", 3.5))
icon("FeatureFlow_PartsList", rect(6, 26, 34, 32), p("M6 37h34M6 48h34M17 26v32", "N", 3), c(48, 16, 11, "B"), p("M40 24L28 32", "B", 3.5), p("M45.500 12l3-1.500v11", "N", 3))
icon("FeatureFlow_NormalTo", rect(8, 22, 36, 34), p("M16 46l9-14 11 10", "B"), arrow(58, 6, 40, 24, "B", 5, 11))
icon("FeatureFlow_Relations", p("M20 10v36M8 46h24", "G", 6), plus(48, 44, "G"))
icon("FeatureFlow_Rel_collinear", p("M6 50l20-14M38 28l20-14", "G", 6), p("M28 34.6l8-5.6", "M", 3.5, "3 6"))
icon("FeatureFlow_Rel_coradial", c(32, 32, 22, "M", 3, dash="5 5"), p("M13 21a22 22 0 0 1 38 0M51 43a22 22 0 0 1-38 0", "G", 6),
     dot(32, 32, "G", 4))
icon("FeatureFlow_Rel_midpoint", p("M8 44L56 20"), p("M17 32l5 10M42 20l5 10", "M", 3.5), dot(32, 32, "G", 9))
icon("FeatureFlow_Mate_width", rect(4, 10, 10, 44, "N2", 2, "N2"), rect(50, 10, 10, 44, "N2", 2, "N2"),
     rect(24, 18, 16, 28, "B2", 2, "B2"), p("M17 32h4M43 32h4", "G", 5))
icon("FeatureFlow_Mate_path", p("M8 50C10 16 30 16 32 32s20 14 24-18", "N", 4, "8 6"), dot(32, 33, "G", 9))
HATCH = p("M8 14L4 20M8 26l-4 6M8 38l-4 6M8 50l-4 6", "N", 3)
BEAM = rect(12, 26, 44, 12, "N2", 2, "N2")
icon("FeatureFlow_Sim_study", box(-13, -13, -10, 26, 26, 14, "N", ox=27, oy=38), arrow(27, 4, 27, 20, "C", 5, 10), plus(51, 50))
icon("FeatureFlow_Sim_fixed", p("M10 8v48", "G", 6), HATCH, BEAM)
icon("FeatureFlow_Sim_slide", rect(8, 10, 48, 14, "N2", 2, "N2"), c(18, 34, 6, "G", 5), c(46, 34, 6, "G", 5), c(32, 34, 6, "G", 5), p("M6 46h52", "N", 5), p("M14 50l-5 7M28 50l-5 7M42 50l-5 7M56 50l-5 7", "N", 3))
icon("FeatureFlow_Sim_round", c(32, 32, 24, "G", 5), c(32, 32, 11, "N", 5, "N2"), dots([(32, 14), (32, 50), (14, 32), (50, 32)], "G", 4.5))
icon("FeatureFlow_Sim_elastic", rect(8, 6, 48, 12, "N2", 2, "N2"), p("M32 18v5l-10 4 20 6-20 6 20 6-10 4v3", "G", 4.5), p("M10 55h44", "N", 5))
icon("FeatureFlow_Sim_shift", rect(6, 16, 20, 32, "M", 3.5), rect(38, 16, 20, 32, "N2", 2, "N2"), arrow(12, 32, 46, 32, "G", 5.5, 12))
icon("FeatureFlow_Sim_torque", c(32, 34, 9, "N", 4, "N2"), p("M14 42A20 20 0 1 1 50 42", "C", 6), fill("M42 40l16-2-8 14z", "C"))
icon("FeatureFlow_Sim_bearing", p("M8 30a24 24 0 0 0 48 0", "N", 6), c(32, 28, 11, "M", 4), p("M32 4v20", "C", 5), p("M20 38l-5 8M32 41v10M44 38l5 8", "C", 4))
icon("FeatureFlow_Sim_remote", rect(6, 44, 30, 13, "N2", 2, "N2"), p("M21 44L48 30M8 44L48 30M36 44L48 30", "M", 3, "4 4"), dot(48, 30, "N", 4), arrow(48, 4, 48, 26, "C", 5.5, 11))
icon("FeatureFlow_Sim_weight", fill("M14 24h36l8 32H6z", "N2"), c(32, 15, 8, "N", 5), arrow(32, 28, 32, 51, "C", 5, 11))
icon("FeatureFlow_Sim_spin", c(32, 32, 12, "N", 4, "N2"), dot(32, 32, "N", 3), arrow(32, 18, 32, 4, "C", 4.5, 9), arrow(46, 32, 60, 32, "C", 4.5, 9), arrow(32, 46, 32, 60, "C", 4.5, 9), arrow(18, 32, 4, 32, "C", 4.5, 9))
icon("FeatureFlow_Sim_radiation", rect(6, 14, 14, 36, "N2", 2, "N2"), p("M26 18q4-5 8 0t8 0 8 0 8 0M26 32q4-5 8 0t8 0 8 0 8 0M26 46q4-5 8 0t8 0 8 0 8 0", "C", 4.5))
icon("FeatureFlow_Sim_source", rect(8, 8, 48, 48, "N", 4.5, "none", 5), p("M32 16c2 8 11 11 11 21a11 11 0 0 1-22 0c0-5 3-8 5-11 1 3 2 4 4 5 1-5 0-10 2-15z", "C", 4.5))
icon("FeatureFlow_Sim_mesh", p("M8 54L32 8L56 54zM20 31h24L32 54z", "N", 4.5), dots([(20, 31), (44, 31), (32, 54)], "B", 5))
icon("FeatureFlow_Sim_finer", p("M6 8h52v48H6zM32 8v48M6 32h52", "N", 4.5), p("M45 32v24M32 44h26", "B", 4))
icon("FeatureFlow_Sim_fem", p("M6 50L16 20h20l10 30zM16 20l10 30 10-30M11 35h30", "N", 3.5), arrow(38, 22, 58, 6, "B", 5.5, 12))
icon("FeatureFlow_Sim_guide", p("M26 14h32M26 32h32M26 50h32", "N", 4.5), p("M6 13l4 5 7-9M6 31l4 5 7-9", "G", 4), c(11, 50, 4, "M", 3.5))
icon("FEM_Examples", p("M8 12q12-6 24 2q12-8 24-2v40q-12-6-24 2q-12-8-24-2zM32 14v40", "N", 4), p("M14 26l6-5 6 5M14 36l6-5 6 5", "B", 3.5), p("M38 24h12M38 34h12M38 44h8", "M", 3.5))
icon("FEM_PostVisualization", p("M8 8v48h48", "N", 4.5), p("M14 46l12-16 10 8 18-24", "B", 5), dots([(26, 30), (36, 38)], "C", 4))
icon("FEM_PostCreateFunctions", fill("M6 40l20-10 20 10-20 10z", "B2"), c(44, 20, 12, "Y", 4, "Y1"))
icon("FEM_ConstantVacuumPermittivity", c(32, 32, 25, "M", 3.5, dash="6 5"), p("M40 21q-4-3-9-3c-11 0-11 13 0 13-13 0-13 15 0 15q6 0 10-4M24 31h12", "B", 5))
icon("FeatureFlow_Sim_force", rect(8, 42, 48, 14, "N2", 2, "N2"), arrow(32, 6, 32, 37, "C", 6, 13))
icon("FeatureFlow_Sim_pressure", rect(8, 42, 48, 14, "N2", 2, "N2"), p("M10 9h44", "C", 4.5), *(arrow(x, 9, x, 36, "C", 4, 9) for x in (12, 32, 52)))
icon("FeatureFlow_Sim_temperature", p("M25 36V14a7 7 0 0 1 14 0v22a13 13 0 1 1-14 0z", "N", 4.5), p("M32 22v24", "C", 5), dot(32, 47, "C", 7.5))
icon("FeatureFlow_Sim_heat", p("M32 6c3 12 16 18 16 34a16 16 0 0 1-32 0c0-8 4-12 7-17 2 5 4 7 6 8 2-8-1-16 3-25z", "C", 4.5), p("M32 40c4 4 6 6 6 10", "Y", 4.5))
icon("FeatureFlow_Sim_convection", p("M6 22h34a8 8 0 1 0-8-8", "B", 5), p("M6 34h44a8 8 0 1 1-8 8", "B", 5), p("M6 46h22a6 6 0 1 1-6 6", "M", 4.5))
icon("FeatureFlow_Sim_flow", p("M4 14h34a7 7 0 1 0-7-7M4 50h34a7 7 0 1 1-7 7", "B", 4.5), p("M4 26c10 0 12-3 18-7M4 38c10 0 12 3 18 7", "M", 4), c(36, 32, 10, "N", 4, "N2"), p("M50 26c4 4 4 8 10 6", "B", 4.5))
icon("FeatureFlow_Sim_inlet", p("M30 14h28M30 50h28", "N", 5), p("M30 14v36", "M", 4, "6 6"), arrow(4, 32, 46, 32, "B", 6, 13))
icon("FeatureFlow_Sim_outlet", p("M6 14h28M6 50h28", "N", 5), p("M34 14v36", "M", 4, "6 6"), arrow(16, 32, 60, 32, "C", 6, 13))
icon("FeatureFlow_Sim_keep", rect(10, 26, 44, 32, "B2", 2, "B2"), p("M20 26v-8a12 12 0 0 1 24 0v8", "N", 5), dot(32, 41, "N1", 5))
icon("FeatureFlow_Sim_run", p("M8 54L20 34l12 20M20 34l12-20 12 20M32 54l12-20 12 20zM20 34h24M32 54H8", "M", 3), fill("M24 22l24 14-24 14z", "B2"))
icon("FeatureFlow_Sim_stress", fill("M8 22h16v20H8z", "C2"), fill("M24 22h16v20H24z", "Y2"), fill("M40 22h16v20H40z", "G2"), p("M8 14v36", "N", 4))
icon("FeatureFlow_Sim_move", p("M10 10v30", "N", 5), p("M10 20h46", "M", 4, "7 5"), p("M10 25c20 0 34 6 44 24", "B", 7))
icon("FeatureFlow_Sim_safety", p("M32 6l22 8v16c0 14-9 23-22 28C19 53 10 44 10 30V14z", "G", 4), p("M21 31l8 8 15-16", "G", 5.5))
icon("FeatureFlow_Sim_optimize", p("M8 12v40M8 14l48 18L8 50M8 32h16l16-6M24 32l16 6", "B", 5.5), dot(56, 32, "C", 5))
icon("FeatureFlow_Sim_solid", box(-17, -17, -14, 34, 34, 28, "B", ox=28, oy=34), plus(52, 52, "G"))
icon("FeatureFlow_Sim_stl", box(-12, -12, -9, 24, 24, 18, "N", ox=32, oy=20), p("M8 42v14h48V42", "N", 4), arrow(32, 34, 32, 50, "B", 5, 10))
NOZZLE = fill("M22 6h20v12l-7 9h-6l-7-9z", "N2") + p("M22 6h20v12l-7 9h-6l-7-9z", "N", 3.5)
icon("FeatureFlow_Print_check", NOZZLE, p("M8 56h48", "N", 5), p("M12 46h20M12 37h20", "B", 6), p("M39 41l6 7 13-16", "G", 5.5))
icon("FeatureFlow_Print_back", dot(48, 32, "Y", 8), arrow(34, 32, 8, 32, "B", 6, 14))
icon("FeatureFlow_Print_next", dot(16, 32, "Y", 8), arrow(30, 32, 56, 32, "B", 6, 14))
icon("FeatureFlow_Print_fix", fill("M8 8h46v12H22L8 34z", "B2"), p("M8 56V8h46v12H22", "N", 4), p("M22 20L8 34", "G", 5.5), p("M44 34v20M34 44h20", "G", 5.5))
icon("FeatureFlow_Print_better", p("M6 57h52", "N", 5), rect(10, 38, 34, 14, "B2", 2, "B2"), rect(10, 8, 14, 24, "M", 3.5, dash="5 4"), p("M34 12c12 0 18 7 18 18", "G", 5), p("M45 25l7 7 7-8", "G", 5))
icon("FeatureFlow_Print_face", p("M6 57h52", "N", 5), rect(16, 8, 32, 20, "N2", 2, "N2"), p("M16 28h32", "B", 6), arrow(32, 34, 32, 51, "B", 5, 11))
icon("FeatureFlow_Print_save", NOZZLE, p("M8 36v20h48V36", "N", 4.5), arrow(32, 32, 32, 49, "B", 5, 11))
icon("FeatureFlow_Claude", p("M14 10h36a6 6 0 0 1 6 6v24a6 6 0 0 1-6 6H32L18 57V46h-4a6 6 0 0 1-6-6V16a6 6 0 0 1 6-6z"),
     dots([(20, 28), (32, 28), (44, 28)], "B", 4))
icon("Inspection_VisualInspection", rect(8, 10, 30, 44, "B2", 2, "B2"), fill("M18 10h20v44H28c-12-14 4-26-10-44z", "G2"),
     fill("M30 10h8v44h-2c-8-18 0-28-6-44z", "C2"), p("M50 10v44M46 10h8M46 32h8M46 54h8", "N", 3.5))

# --- tree view --------------------------------------------------------------
TREE = p("M14 12v36h14M14 28h14", "N") + rect(6, 6, 18, 11, "N2", 2, "N2") + rect(30, 23, 22, 11, "N2", 2, "N2")
icon("tree-sync-view", TREE, c(43, 45, 10, "B") + p("M50 52l8 8", "B", 5))
icon("tree-sync-sel", TREE, rect(30, 43, 22, 11, "B2", 2, "B2"), arrow(60, 48, 54, 48, "B", 3, 5))
icon("tree-sync-pla", TREE, arrow(40, 42, 40, 58, "B"), arrow(34, 50, 56, 50, "B"))
icon("tree-pre-sel", TREE, rect(30, 43, 22, 11, "B", 3.5, dash="5 4"))
icon("tree-rec-sel", TREE, dot(42, 49, "C", 9))
icon("tree-goto-sel", TREE, arrow(28, 49, 56, 49, "B", 5, 10))
