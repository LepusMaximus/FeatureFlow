# SPDX-License-Identifier: LGPL-2.1-or-later
"""The report of a strength study: inputs, mesh, results and a picture on one page."""
import base64
import html
import os
import tempfile

import FreeCAD as App
import numpy as np
from PySide import QtWidgets

from . import femsetup, simulation, simview
from .catalog import tr


def _num(number, unit="", digits=3):
    return simulation.text(float(f"{number:.{digits}g}"), unit).strip()


def reactions(target, data):
    """[(label, force and moment)] of the supports, in the order in which the solver got them."""
    found = data.get("reactions")
    if found is None:
        return []
    plain = [o for o, k in simulation.active(target) if k == "fixed"]
    others = [o for o, k in simulation.active(target)
              if k in simulation.SUPPORTS and k != "fixed"]
    labels = ([plain[0].Label] if plain else []) + [o.Label for o in others]
    return list(zip(labels, found)) if len(labels) == len(found) else []


def _vector(values, unit):
    """Only the one number that counts if a force or moment follows an axis."""
    large = np.flatnonzero(np.abs(values) > 1e-3 * np.abs(values).max())
    if len(large) == 1:
        return f"{'XYZ'[large[0]]} {_num(values[large[0]], unit)}"
    return "{} ({})".format(_num(np.linalg.norm(values), unit), ", ".join(
        f"{a} {_num(x)}" for a, x in zip("XYZ", values)))


def tell_reactions(target, data):
    out = []
    for label, both in reactions(target, data):
        said = [_vector(v, unit) for v, unit in ((both[:3], "N"), (both[3:] / 1000, "N m"))
                if np.any(v)]
        out.append("{}: {}".format(label, ", ".join(said) or _num(0, "N")))
    return tr("Forces of the supports: {}.").format("; ".join(out)) if out else ""


def _picture(view):
    if QtWidgets.QApplication.platformName() == "offscreen":
        return ""  # FreeCAD would end itself: there is no 3D view to draw
    path = os.path.join(tempfile.mkdtemp(), "view.png")
    try:
        view._view.saveImage(path, 1400, 900, "White")
        with open(path, "rb") as file:
            return base64.b64encode(file.read()).decode()
    except Exception as error:  # the page is useful without it, too
        App.Console.PrintWarning(f"FeatureFlow: {error}\n")
        return ""
    finally:
        if os.path.exists(path):
            os.remove(path)
        os.rmdir(os.path.dirname(path))


def _describe(target, obj, kind):
    parts = []
    if kind in simulation.UNITS:
        parts.append(_num(simulation.value(obj), simulation.UNITS[kind], 6))
    if kind in ("force", "bearing"):
        way = simulation.direction(target, obj)
        parts.append(tr("direction {}").format("({})".format(", ".join(_num(x) for x in way))))
    if kind in femsetup.FIELDS:
        now = femsetup.data(obj)
        for key, label, unit, _usual, _low in femsetup.FIELDS[kind]:
            value = now[key]
            if value is None or value is False:
                continue
            parts.append(tr(label) + ("" if value is True else " " + (
                value if isinstance(value, str) else _num(value, unit, 6))))
    return ", ".join(parts)


def page(target, obj, view):
    """The report as HTML."""
    data = simulation.load(obj)
    say = html.escape

    def table(rows):
        return "<table>" + "".join("<tr>" + "".join(
            f"<td>{say(str(c))}</td>" for c in row) + "</tr>" for row in rows) + "</table>"

    parts = [f"<h1>{say(simulation.part(target).Label)}</h1>", "<p>{}: {}. {}</p>".format(
        say(tr("Simulation")), say(tr(simulation.STUDIES[simulation.study_kind(target)])),
        say(App.ActiveDocument.Label if App.ActiveDocument else ""))]
    picture = _picture(view) if view is not None and view.shown() else ""
    if picture:
        field, low, high, unit, note = view.legend.content
        parts.append(f'<img src="data:image/png;base64,{picture}" alt="">')
        stops = ", ".join("rgb({},{},{})".format(*c) for c in simview.colors(field, 12))
        parts.append('<div class="scale"><span>{}</span><i style="background:linear-gradient('
                     'to right, {})"></i><span>{}</span></div><p>{}. {}</p>'.format(
                         say(_num(low, unit)), stops, say(_num(high, unit)),
                         say(tr(simview.FIELDS[field])), say(note)))
    parts.append(f"<h2>{say(tr('Result'))}</h2>")
    rows = []
    if obj.MaxStress:
        rows += [(tr("Highest stress (von Mises)"), _num(obj.MaxStress, "MPa", 4)),
                 (tr("Safety Factor"), _num(simulation.safety(target, obj)))]
    if obj.MaxMove:
        rows.append((tr("Deflection"), _num(obj.MaxMove, "mm", 4)))
    if "temperature" in data:
        rows.append((tr("Temperature"), "{} – {}".format(
            _num(obj.MinTemperature, "°C"), _num(obj.MaxTemperature, "°C"))))
    rows += [(tr("Shape {}").format(i + 1), _num(f, "Hz", 4))
             for i, f in enumerate(obj.Frequencies)]
    rows += [(tr("Shape {}").format(i + 1), tr("{} times the load").format(_num(f, "", 4)))
             for i, f in enumerate(obj.Factors)]
    parts.append(table(rows))
    found = reactions(target, data)
    if found:
        parts.append(f"<h2>{say(tr('Balance of forces'))}</h2>")
        rows = [("", "X", "Y", "Z")] + [(label, *(_num(x, "N", 4) for x in both[:3]))
                                        for label, both in found]
        rows.append((tr("Loads"), *(_num(x, "N", 4) for x in data["force"])))
        rows += [(tr("{}: moment").format(label), *(_num(x / 1000, "N m", 4) for x in both[3:]))
                 for label, both in found if np.any(both[3:])]
        parts.append(table(rows))
    parts.append(f"<h2>{say(tr('Material'))}</h2>")
    rows = [("", tr("Young's modulus"), tr("Poisson's ratio"), tr("Yield strength"), tr("Density"))]
    for item, _shape in simulation.members(target):
        one = simulation.material(target, item)
        if one:
            rows.append((f"{item.Label}: {one['name']}", _num(one["young"], "MPa", 6),
                         _num(one["poisson"]), _num(one["strength"], "MPa", 4),
                         _num(one["density"], "kg/m³", 5)))
    parts.append(table(rows))
    parts.append(f"<h2>{say(tr('Supports and loads'))}</h2>")
    parts.append(table([(o.Label, tr("{} faces").format(len(simulation.faces(o))),
                         _describe(target, o, k)) for o, k in simulation.active(target)]))
    if simulation.is_assembly(simulation.part(target)):
        parts.append(f"<h2>{say(tr('Contact'))}</h2>")
        rows = []
        for pair, _gap in femsetup.near(target):
            how = femsetup.rule(target, pair)
            more = f"µ {_num(how['friction'])}" if how["kind"] == "friction" else ""
            if how["overlap"] and how["kind"] in femsetup.STEPWISE:
                more += f" δ {_num(how['overlap'], 'mm')}"
            rows.append((" – ".join(target.Document.getObject(n).Label for n in pair),
                         tr(femsetup.KINDS[how["kind"]]), more.strip()))
        parts.append(table(rows))
    if "quality" in data:
        parts.append(f"<h2>{say(tr('Mesh'))}</h2>")
        parts += [f"<p>{say(text)}</p>" for text in (
            *femsetup.tell_mesh(data), femsetup.tell_accuracy(data)) if text]
    parts.append("<p><small>{}</small></p>".format(say(tr(
        "Made with FeatureFlow for FreeCAD, Gmsh and CalculiX. It does not replace the check by an "
        "engineer where people or property depend on the part."))))
    return ('<!DOCTYPE html><html><head><meta charset="utf-8"><title>{}</title><style>'
            "body{{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:32px auto;padding:0 20px;"
            "color:#1d2530;background:#fff}}h1{{margin-bottom:0}}h2{{font-size:18px;margin-top:28px}}"
            "img{{width:100%;border:1px solid #d9dee5;border-radius:8px}}table{{border-collapse:"
            "collapse;width:100%}}td{{padding:5px 10px 5px 0;border-bottom:1px solid #e4e8ed;"
            "vertical-align:top}}.scale{{display:flex;gap:10px;align-items:center;margin-top:8px}}"
            ".scale i{{flex:1;height:12px;border-radius:6px}}"
            "</style></head><body>{}</body></html>").format(
                say(simulation.part(target).Label), "".join(parts))


def write(path, target, obj, view=None):
    with open(path, "w", encoding="utf-8") as file:
        file.write(page(target, obj, view))
