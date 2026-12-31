# SPDX-License-Identifier: LGPL-2.1-or-later
"""Simulation studies: how strong is a part, and where can material go.

A study is an ordinary FEM analysis of FreeCAD with its material, supports and loads, so
the FEM workbench can open it too. The calculation runs in a program of its own (see the
solver folder), which uses the Gmsh and CalculiX that come with FreeCAD.
"""
import hashlib
import json
import os
import shutil
import tempfile

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from .catalog import N, tr

V = App.Vector
PART, KEEP = "FeatureFlowPart", "FeatureFlowKeep"
AXIS, FLIP = "FeatureFlowAxis", "FeatureFlowFlip"
KIND = "FeatureFlowResult"  # "part" or "shape"
SHARE, FINE = "FeatureFlowShare", "FeatureFlowFine"
OWN = "FeatureFlowMaterial"

# key: (name, Young's modulus MPa, Poisson, density kg/m3, yield strength MPa); usual values
MATERIALS = {
    "s235": (N("Steel S235"), 210000, .30, 7850, 235),
    "s355": (N("Steel S355"), 210000, .30, 7850, 355),
    "c45": (N("Steel C45, normalized"), 210000, .30, 7850, 305),
    "42crmo4": (N("Steel 42CrMo4, tempered"), 210000, .30, 7850, 650),
    "1.4301": (N("Stainless steel 1.4301"), 200000, .30, 7900, 210),
    "gjs400": (N("Cast iron GJS-400-15"), 169000, .275, 7100, 250),
    "6060": (N("Aluminum 6060 T66"), 70000, .33, 2700, 150),
    "6082": (N("Aluminum 6082 T6"), 70000, .33, 2700, 250),
    "7075": (N("Aluminum 7075 T6"), 71000, .33, 2800, 460),
    "tial6v4": (N("Titanium Ti-6Al-4V"), 114000, .34, 4430, 830),
    "pom": (N("Plastic POM"), 2800, .35, 1410, 65),
    "abs": (N("Plastic ABS"), 2100, .37, 1050, 40),
    "petg": (N("Plastic PETG"), 2000, .38, 1270, 45),
    "pla": (N("Plastic PLA"), 3300, .35, 1240, 45),
}
FINENESS = {  # factor on the element size, cells and steps of the optimization
    "fast": (1.7, 14000, 30), "normal": (1.0, 40000, 40), "fine": (.6, 110000, 50)}

TITLE = N("Set here:")
TABLE = {
    "fixed": (N("Fix"), "FEM_ConstraintFixed"),
    "force": (N("Force"), "FEM_ConstraintForce"),
    "pressure": (N("Pressure"), "FEM_ConstraintPressure"),
    "keep": (N("Keep Material"), "Part_Box_Parametric"),
}
EDITABLE = ("force", "pressure")
_TYPES = {"Fem::ConstraintFixed": "fixed", "Fem::ConstraintForce": "force",
          "Fem::ConstraintPressure": "pressure"}


def _fem():
    """FreeCAD's FEM modules; loading them takes a moment, so only when needed."""
    import FemGui
    import ObjectsFem

    return ObjectsFem, FemGui


def _add(obj, kind, name, value=None):
    if name not in obj.PropertiesList:
        obj.addProperty("App::Property" + kind, name, "FeatureFlow")
        obj.setEditorMode(name, 1)
    if value is not None:
        setattr(obj, name, value)


# --- the study --------------------------------------------------------------------------

def study(doc=None):
    """The study of the document, or None."""
    doc = doc or App.ActiveDocument
    for obj in doc.Objects if doc else ():
        if PART in obj.PropertiesList and getattr(obj, PART) is not None:
            return obj
    return None


def part(target):
    return getattr(target, PART)


def _solid(obj):
    shape = getattr(obj, "Shape", None)
    return shape is not None and not shape.isNull() and len(shape.Solids) == 1


def whole(obj, sub):
    """(part, face name) for something selected; the face name may be empty."""
    names = sub.split(".")
    path = [obj]
    for name in names[:-1]:
        child = next((o for o in path[-1].OutList + obj.Document.Objects if o.Name == name), None)
        if child is None:
            break
        path.append(child)
    face = names[-1] if names[-1].startswith("Face") else ""
    owner = next((o for o in path if o.TypeId == "PartDesign::Body"), path[-1])
    if owner is path[-1] and hasattr(owner, "getParentGeoFeatureGroup"):
        group = owner.getParentGeoFeatureGroup()
        if group is not None and group.TypeId == "PartDesign::Body":
            owner = group
    if face and path[-1] is not owner and path[-1] is not getattr(owner, "Tip", None):
        face = _same_face(owner, path[-1], face)
    return owner, face


def _same_face(owner, feature, name):
    """The face of the finished part that an earlier feature's face still is."""
    try:
        wanted = feature.Shape.getElement(name)
    except Exception:
        return ""
    for i, face in enumerate(owner.Shape.Faces, 1):
        if (abs(face.Area - wanted.Area) < 1e-6 * wanted.Area
                and (face.CenterOfMass - wanted.CenterOfMass).Length < 1e-5):
            return f"Face{i}"
    return ""


def candidates(doc=None):
    """Parts that can be calculated: the selected one, else those that can be seen."""
    doc = doc or App.ActiveDocument
    if doc is None:
        return []
    for item in Gui.Selection.getSelectionEx("", 0):
        for sub in item.SubElementNames or ("",):
            owner, _face = whole(item.Object, sub)
            if _solid(owner):
                return [owner]
    found = []
    for obj in doc.Objects:
        if (_solid(obj) and obj.ViewObject and obj.ViewObject.Visibility
                and (obj.TypeId == "PartDesign::Body" or (
                    obj.isDerivedFrom("Part::Feature")
                    and not obj.isDerivedFrom("PartDesign::Feature")))):
            found.append(obj)
    return found


def _undoable(doc, title, action):
    doc.openTransaction(title)
    try:
        result = action()
    except Exception:
        doc.abortTransaction()
        raise
    doc.commitTransaction()
    doc.recompute()
    return result


def create(obj):
    """A new study for a part, with steel to begin with."""
    objects_fem, fem_gui = _fem()
    doc = obj.Document

    def make():
        new = objects_fem.makeAnalysis(doc, "Simulation")
        new.Label = tr("Simulation")
        _add(new, "Link", PART, obj)
        _add(new, "LinkSubList", KEEP)
        _add(new, "Float", SHARE, .4)
        _add(new, "String", FINE, "normal")
        material = objects_fem.makeMaterialSolid(doc, "Material")
        new.addObject(material)
        _add(material, "String", OWN)
        _put_material(material, "s235", *MATERIALS["s235"])
        return new

    new = _undoable(doc, tr("New Study"), make)
    fem_gui.setActiveAnalysis(new)
    return new


def set_option(target, name, value):
    if getattr(target, name) != value:
        _undoable(target.Document, tr("Simulation"), lambda: setattr(target, name, value))


# --- material ---------------------------------------------------------------------------

def _material(target):
    return next((o for o in target.Group if o.isDerivedFrom("App::MaterialObject")), None)


def _put_material(obj, key, name, young, poisson, density, strength):
    data = dict(obj.Material)
    data.update({"Name": tr(name), "YoungsModulus": f"{young} MPa",
                 "PoissonRatio": str(poisson), "Density": f"{density} kg/m^3",
                 "YieldStrength": f"{strength} MPa"})
    obj.Material = data
    obj.Label = tr(name)
    setattr(obj, OWN, key)


def set_material(target, key, values=None):
    """key from MATERIALS, or "own" with (name, modulus, Poisson, density, strength)."""
    obj = _material(target)
    _undoable(target.Document, tr("Material"),
              lambda: _put_material(obj, key, *(values or MATERIALS[key])))


def material(target):
    """key, name, young, poisson, density (kg/m3), strength of the study's material."""
    obj = _material(target)
    if obj is None:
        return None
    data = obj.Material

    def number(name, unit, default):
        try:
            return float(App.Units.Quantity(data.get(name, "")).getValueAs(unit))
        except Exception:
            return default

    try:
        poisson = float(data.get("PoissonRatio", ".3"))
    except ValueError:
        poisson = .3
    return {"key": getattr(obj, OWN, ""), "name": data.get("Name", obj.Label),
            "young": number("YoungsModulus", "MPa", 0.), "poisson": poisson,
            "density": number("Density", "kg/m^3", 0.),
            "strength": number("YieldStrength", "MPa", 0.)}


# --- supports and loads -------------------------------------------------------------------

def conditions(target, kind=None):
    """(object, kind) of the supports and loads in the order they were made."""
    return [(o, _TYPES[o.TypeId]) for o in target.Group
            if o.TypeId in _TYPES and kind in (None, _TYPES[o.TypeId])]


def faces(obj):
    """Names of the faces a support or load acts on."""
    return [n for _o, names in obj.References for n in names if n.startswith("Face")]


def kept_faces(target):
    return [n for _o, names in getattr(target, KEEP) or () for n in names]


def _shape(target):
    return part(target).Shape


def _inward(target, names):
    """The mean direction into the material at these faces; None for a full hole."""
    total, area = V(), 0
    shape = _shape(target)
    for name in names:
        face = shape.getElement(name)
        points, triangles = face.tessellate(.1)
        for a, b, c in triangles:
            cross = (points[b] - points[a]).cross(points[c] - points[a])
            total += cross
            area += cross.Length
    if area < 1e-12 or total.Length < .05 * area:
        return None
    return total.multiply(-1 / total.Length)


def direction(target, obj):
    axis = getattr(obj, AXIS, "") or "normal"
    way = {"x": V(1, 0, 0), "y": V(0, 1, 0), "z": V(0, 0, 1)}.get(axis)
    if way is None:
        try:
            way = _inward(target, faces(obj))
        except Exception:  # a face is gone after a change of the model
            way = None
        way = way or V(0, 0, -1)
    return way * (-1 if getattr(obj, FLIP, False) else 1)


def show_directions(target):
    """Turns the arrows; FreeCAD resets them when the face moves."""
    for obj, _kind in conditions(target, "force"):
        way = direction(target, obj)
        if (obj.DirectionVector - way).Length > 1e-6:
            obj.DirectionVector = way


def value(obj):
    """Newtons of a force, MPa of a pressure."""
    if obj.TypeId == "Fem::ConstraintForce":
        return float(obj.Force.getValueAs("N"))
    return float(obj.Pressure.getValueAs("MPa")) * (-1 if obj.Reversed else 1)


def set_value(target, obj, number):
    def change():
        if obj.TypeId == "Fem::ConstraintForce":
            if number < 0:
                setattr(obj, FLIP, not getattr(obj, FLIP))
            obj.Force = f"{abs(number)} N"
        else:
            obj.Pressure = f"{abs(number)} MPa"
            obj.Reversed = number < 0  # it pulls

    _undoable(target.Document, tr(TABLE[_TYPES[obj.TypeId]][0]), change)
    show_directions(target)


def set_direction(target, obj, axis=None, flip=None):
    def change():
        if axis is not None:
            setattr(obj, AXIS, axis)
        if flip is not None:
            setattr(obj, FLIP, flip)
        obj.DirectionVector = direction(target, obj)

    _undoable(target.Document, tr("Force"), change)
    show_directions(target)


def add(target, kind, names, number=None):
    """A support or load on faces. Returns its object."""
    objects_fem, _gui = _fem()
    doc, owner = target.Document, part(target)
    refs = [(owner, n) for n in names]

    def make():
        if kind == "keep":
            now = kept_faces(target)
            setattr(target, KEEP, [(owner, n) for n in now + [n for n in names if n not in now]])
            return target
        # A face is either held or loaded.
        for obj, other in conditions(target):
            if kind == "fixed" or other == "fixed":
                _take_faces(obj, names)
        if kind == "fixed":
            present = conditions(target, "fixed")
            if present:
                obj = present[0][0]
                obj.References = [(owner, n) for n in faces(obj)] + refs
                return obj
            obj = objects_fem.makeConstraintFixed(doc, "Fixed")
        elif kind == "force":
            obj = objects_fem.makeConstraintForce(doc, "Force")
            _add(obj, "String", AXIS, "normal")
            _add(obj, "Bool", FLIP, False)
        else:
            obj = objects_fem.makeConstraintPressure(doc, "Pressure")
        number_of = len(conditions(target, kind))
        obj.Label = tr(TABLE[kind][0]) + (f" {number_of + 1}" if kind != "fixed" else "")
        obj.References = refs
        target.addObject(obj)
        if kind == "force":
            obj.Force = f"{number or 1000} N"
            obj.DirectionVector = direction(target, obj)
        elif kind == "pressure":
            obj.Pressure = f"{number or 1} MPa"
        return obj

    obj = _undoable(doc, tr(TABLE[kind][0]), make)
    show_directions(target)
    return obj


def _take_faces(obj, names):
    left = [(o, n) for o, subs in obj.References for n in subs if n not in names]
    if len(left) == sum(len(subs) for _o, subs in obj.References):
        return
    if left:
        obj.References = left
    else:
        obj.Document.removeObject(obj.Name)


def delete(target, obj):
    _undoable(target.Document, tr("Delete"), lambda: obj.Document.removeObject(obj.Name))


def missing(target):
    """What the study still needs before it can be calculated: a list of texts."""
    out = []
    if not _solid(part(target)):
        out.append(tr("The part has no solid body."))
        return out
    number = len(_shape(target).Faces)
    known = {f"Face{i}" for i in range(1, number + 1)}
    if not any(faces(o) for o, _k in conditions(target, "fixed")):
        out.append(tr("Fix at least one face."))
    if not (conditions(target, "force") or conditions(target, "pressure")):
        out.append(tr("Add a force or a pressure."))
    for obj, _kind in conditions(target):
        if not faces(obj) or not set(faces(obj)) <= known:
            out.append(tr("“{}” has lost its face. Set it again.").format(obj.Label))
    data = material(target)
    if not data or data["young"] <= 0 or data["strength"] <= 0:
        out.append(tr("Choose a material."))
    return out


# --- the bar beside the pointer (see relationbar.py) ----------------------------------------

def selected(target):
    """The selected faces of the study's part; None if anything else is selected."""
    names = []
    for item in Gui.Selection.getSelectionEx("", 0):
        for sub in item.SubElementNames or ("",):
            owner, face = whole(item.Object, sub)
            if owner != part(target) or not face:
                return None
            if face not in names:
                names.append(face)
    return names


def applicable(target, names):
    held = {n for o, _k in conditions(target, "fixed") for n in faces(o)}
    return [k for k in TABLE if not (k == "fixed" and set(names) <= held)
            and not (k == "keep" and set(names) <= set(kept_faces(target)))]


def existing(target, names):
    """(name, kind) of what acts on one of the faces."""
    out = [(o.Name, k) for o, k in conditions(target) if set(faces(o)) & set(names)]
    if set(kept_faces(target)) & set(names):
        out.append((KEEP, "keep"))
    return out


def describe(target, name):
    """The value to show beside an entry of the bar."""
    obj = target.Document.getObject(name)
    if obj is None or obj.TypeId not in _TYPES or _TYPES[obj.TypeId] not in EDITABLE:
        return ""
    return text(value(obj), "N" if obj.TypeId == "Fem::ConstraintForce" else "MPa")


def text(number, unit):
    digits = 0 if abs(number) >= 1000 else 1 if abs(number) >= 100 else 2 if abs(number) >= 1 else 4
    shown = QtCore.QLocale().toString(float(number), "f", digits)
    point = QtCore.QLocale().decimalPoint()
    if point in shown:
        shown = shown.rstrip("0").rstrip(point)
    return f"{shown} {unit}"


def _ask(kind, start):
    unit = "N" if kind == "force" else "MPa"
    number, ok = QtWidgets.QInputDialog.getDouble(
        Gui.getMainWindow(), tr(TABLE[kind][0]), f"{tr(TABLE[kind][0])} ({unit})", start,
        -1e9, 1e9, 3)
    return number if ok and number else None


def apply(target, kind, names, number=None):
    if kind in EDITABLE:
        number = number or _ask(kind, 1000. if kind == "force" else 1.)
        if number is None:
            return ""
    obj = add(target, kind, names, abs(number) if number else None)
    if number and number < 0:
        set_value(target, obj, number)
    return ""


def remove(target, name):
    if name == KEEP:
        names = selected(target) or []
        left = [n for n in kept_faces(target) if n not in names]
        _undoable(target.Document, tr("Delete"),
                  lambda: setattr(target, KEEP, [(part(target), n) for n in left]))
    else:
        delete(target, target.Document.getObject(name))


def edit(target, name, number=None):
    obj = target.Document.getObject(name)
    if number is None:
        number = _ask(_TYPES[obj.TypeId], value(obj))
    if number:
        set_value(target, obj, number)
    return ""


# --- calculation ------------------------------------------------------------------------

def signature(target):
    """Changes with everything that changes the result."""
    shape, data = _shape(target), material(target) or {}
    box = shape.BoundBox
    parts = [len(shape.Faces), len(shape.Edges), round(shape.Volume, 4), round(shape.Area, 4),
             *(round(x, 4) for x in (box.XMin, box.YMin, box.ZMin, box.XMax, box.YMax, box.ZMax)),
             data.get("young"), data.get("poisson")]
    for obj, kind in conditions(target):
        parts += [kind, sorted(faces(obj))]
        if kind != "fixed":
            parts.append(round(value(obj), 6))
        if kind == "force":
            parts += [round(x, 5) for x in direction(target, obj)]
    return hashlib.sha1(repr(parts).encode()).hexdigest()


def element_size(shape, factor):
    """From the mean wall thickness, but bounded for very thick and very thin parts."""
    length = shape.BoundBox.DiagonalLength
    size = min(max(2 * shape.Volume / shape.Area * .8, length / 60), length / 12) * factor
    # About 8 elements per cube of that size; keep to what a desktop computer solves quickly.
    limit = (8 * shape.Volume / 250000) ** (1 / 3)
    return max(size, limit)


def job(target, folder, optimize):
    """Writes the files for solver/simsolver.py."""
    import numpy as np

    shape = _shape(target).copy()
    data = material(target)
    factor, cells, steps = FINENESS[getattr(target, FINE)]
    number = {f"Face{i}": i for i in range(1, len(shape.Faces) + 1)}

    def ids(names):
        return [number[n] for n in names]

    loads = []
    for obj, kind in conditions(target):
        if kind == "force":
            way = direction(target, obj) * value(obj)
            loads.append({"type": kind, "faces": ids(faces(obj)), "vector": list(way)})
        elif kind == "pressure":
            loads.append({"type": kind, "faces": ids(faces(obj)), "value": value(obj)})
    fixed = sorted({i for o, _k in conditions(target, "fixed") for i in ids(faces(o))})
    out = {"young": data["young"], "poisson": data["poisson"], "fixed": fixed, "loads": loads,
           "size": element_size(shape, factor), "gmsh": program("gmsh"), "ccx": program("ccx"),
           "keep": [fixed] + [x["faces"] for x in loads] + (
               [ids(kept_faces(target))] if kept_faces(target) else [])}
    if optimize:
        out["optimize"] = {"share": getattr(target, SHARE), "cells": cells, "steps": steps,
                           "layers": 2, "radius": 2.2}
        exact = min(.05, shape.BoundBox.DiagonalLength / 4000)
        shape.tessellate(exact)
        points, triangles, face = [], [], []
        for i, one in enumerate(shape.Faces, 1):
            own, corners = one.tessellate(exact)
            triangles += [[k + len(points) for k in t] for t in corners]
            face += [i] * len(corners)
            points += [tuple(p) for p in own]
        np.savez(os.path.join(folder, "body.npz"), vertices=np.array(points, float),
                 triangles=np.array(triangles, int), face=np.array(face, int))
    solid = shape.Solids[0]
    solid.exportBrep(os.path.join(folder, "part.brep"))
    with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as file:
        json.dump(out, file)


def program(name):
    """Path of Gmsh or CalculiX: from FreeCAD's preferences, else beside FreeCAD."""
    group, key = {"gmsh": ("Gmsh", "gmshBinaryPath"), "ccx": ("Ccx", "ccxBinaryPath")}[name]
    chosen = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Fem/" + group).GetString(key)
    for place in (chosen, os.path.join(App.getHomePath(), "bin", name), name):
        found = shutil.which(place) if place else None
        if found:
            return found
    return ""


ERRORS = {
    "mesh": N("No mesh could be made. Does the part have tiny edges or faces, or gaps?"),
    "solve": N("The solver found no solution. Try a finer or coarser setting."),
    "load": N("A load has no effect on the part."),
    "fixed": N("Fix at least one face."),
}
PHASES = {"mesh": N("Making the mesh"), "solve": N("Calculating stresses"),
          "optimize": N("Finding the best shape"), "shape": N("Smoothing the shape"),
          "check": N("Checking the new shape")}
_SHARES = {"mesh": (0, .08), "solve": (.08, 1.), "optimize": (.12, .72), "shape": (.72, .8),
           "check": (.8, 1.)}


class Runner(QtCore.QObject):
    """Runs one calculation at a time without blocking FreeCAD."""

    progress = QtCore.Signal(str, float)
    finished = QtCore.Signal(str)  # empty, or what went wrong

    def __init__(self, parent=None):
        super().__init__(parent)
        self._process = None
        self._folder = None
        self.message = ""

    def running(self):
        return self._process is not None

    def start(self, target, optimize=False):
        """Returns what is missing, or an empty text."""
        from freecad.utils import get_python_exe

        if self.running():
            return ""
        lacking = missing(target)
        if lacking:
            return lacking[0]
        python = get_python_exe()
        for name, path in (("Gmsh", program("gmsh")), ("CalculiX", program("ccx")),
                           ("Python", python)):
            if not path:
                return tr("{} was not found. FreeCAD usually brings it along.").format(name)
        self._target, self._optimize = target, optimize
        self._signature = signature(target)
        self._folder = tempfile.mkdtemp(prefix="featureflow_")
        try:
            job(target, self._folder, optimize)
        except Exception as error:
            self._clean()
            return str(error)
        self._error = self._unchecked = ""
        self._phase, self._rest = "mesh", b""
        self._process = process = QtCore.QProcess(self)
        process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        process.readyRead.connect(self._read)
        process.finished.connect(self._done)
        process.errorOccurred.connect(self._failed)
        script = os.path.join(os.path.dirname(__file__), "solver", "simsolver.py")
        process.start(python, ["-B", script, self._folder])
        self.progress.emit(tr(PHASES["mesh"]), 0.)
        return ""

    def cancel(self):
        if self.running():
            self._error = "cancel"
            self._process.closeWriteChannel()  # the program then stops its helpers

    def shut_down(self):
        """At the end of the session; does not wait for signals."""
        if self.running():
            process, self._process = self._process, None
            process.blockSignals(True)
            process.closeWriteChannel()
            if not process.waitForFinished(1500):
                process.kill()
                process.waitForFinished(500)
            self._clean()

    def _read(self):
        data = self._rest + bytes(self._process.readAll())
        *lines, self._rest = data.split(b"\n")
        for line in lines:
            words = line.decode(errors="replace").split()
            if not words:
                continue
            if words[0] == "PHASE":
                self._phase = words[1]
                self._report(0)
            elif words[0] == "STEP":
                self._report(int(words[1]) / int(words[2]))
            elif words[0] == "ERROR":
                self._error = words[1]
            elif words[0] == "UNCHECKED":
                self._unchecked = words[1]
            elif words[0] != "DONE":
                App.Console.PrintLog("FeatureFlow: " + " ".join(words) + "\n")
                self.message = " ".join(words)

    def _report(self, part_done):
        first, last = _SHARES[self._phase]
        if self._optimize and self._phase == "solve":
            last = .12
        self.progress.emit(tr(PHASES[self._phase]), first + (last - first) * part_done)

    def _failed(self, error):
        if error == QtCore.QProcess.FailedToStart:
            self._done(1)

    def _done(self, code, *_status):
        if self._process is None:
            return
        self._read()
        self._process.deleteLater()
        self._process = None
        message = ""
        if self._error == "cancel":
            message = tr("Cancelled.")
        elif self._error or code:
            message = tr(ERRORS[self._error]) if self._error in ERRORS else tr(
                "The calculation stopped: {}").format(self.message or code)
        else:
            try:
                store(self._target, self._folder, self._signature, self._optimize)
                if self._unchecked:
                    message = tr("The new shape is there, but it could not be checked.")
            except Exception as error:
                message = tr("The calculation stopped: {}").format(error)
        self._clean()
        self.finished.emit(message)

    def _clean(self):
        if self._folder:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None


# --- results ----------------------------------------------------------------------------

def result(target, kind="part"):
    return next((o for o in target.Group if getattr(o, KIND, "") == kind), None)


def shape_mesh(target):
    """The optimized shape as a mesh object."""
    return result(target, "mesh")


def outdated(target, obj):
    return obj.Signature != signature(target)


def store(target, folder, mark, optimize):
    doc = target.Document
    import Mesh
    import numpy as np

    def make():
        _store_result(target, "part", os.path.join(folder, "part_result.npz"), mark,
                      _shape(target).Volume)
        if not optimize:
            return
        old = result(target, "shape")
        if old is not None:
            doc.removeObject(old.Name)
        data = np.load(os.path.join(folder, "shape.npz"))
        mesh = Mesh.Mesh(data["points"][data["triangles"]].tolist())
        obj = shape_mesh(target)
        if obj is None:
            obj = doc.addObject("Mesh::Feature", "OptimizedShape")
            _add(obj, "String", KIND, "mesh")
            _add(obj, "String", "Signature")
            _add(obj, "Float", "Share")
            target.addObject(obj)
        obj.Label = tr("Optimized Shape")
        obj.Mesh = mesh
        obj.Signature = mark
        obj.Share = float(data["share"])
        if obj.ViewObject:
            obj.ViewObject.ShapeAppearance = (App.Material(DiffuseColor=(.55, .68, .82)),)
            obj.ViewObject.Visibility = False
        checked = os.path.join(folder, "shape_result.npz")
        if os.path.exists(checked):
            _store_result(target, "shape", checked, mark, mesh.Volume)

    _undoable(doc, tr("Calculate"), make)


def _store_result(target, kind, path, mark, volume):
    import numpy as np

    doc = target.Document
    obj = result(target, kind)
    if obj is None:
        obj = doc.addObject("App::FeaturePython", "Result")
        _add(obj, "String", KIND, kind)
        _add(obj, "FileIncluded", "Data")
        _add(obj, "String", "Signature")
        for name in ("MaxStress", "MaxMove", "Volume"):
            _add(obj, "Float", name)
        _add(obj, "Bool", "MaxAtSupport")
        _add(obj, "Integer", "Elements")
        target.addObject(obj)
        obj.Label = tr("Result") if kind == "part" else tr("Result of the Optimized Shape")
        if obj.ViewObject:
            obj.ViewObject.Proxy = 0
    with np.load(path) as data:
        obj.MaxStress = float(data["mises"].max())
        obj.MaxAtSupport = bool(data["fixed"][data["mises"].argmax()])
        obj.MaxMove = float(np.linalg.norm(data["move"], axis=1).max())
        obj.Elements = int(data["cells"])
    obj.Data = path
    obj.Volume = volume
    obj.Signature = mark


def load(obj):
    """The arrays of a result."""
    import numpy as np

    with np.load(obj.Data) as data:
        return {name: data[name] for name in data.files}


def safety(target, obj):
    data = material(target)
    return data["strength"] / obj.MaxStress if obj.MaxStress else float("inf")


def mass(target, volume):
    """Kilograms for a volume in mm3."""
    return volume * 1e-9 * (material(target) or {}).get("density", 0)


def make_solid(target):
    """The optimized shape as a body that other features and assemblies can use."""
    import Part

    doc, source = target.Document, shape_mesh(target)

    def make():
        mesh = source.Mesh.copy()
        if mesh.CountFacets > 12000:
            mesh.decimate(12000)
        shape = Part.Shape()
        shape.makeShapeFromMesh(mesh.Topology, .01)
        shape = Part.makeSolid(shape)
        if shape.Volume < 0:
            shape.reverse()
        obj = doc.addObject("Part::Feature", "LightPart")
        obj.Shape = shape.removeSplitter()
        obj.Label = tr("{} (optimized)").format(part(target).Label)
        return obj

    return _undoable(doc, tr("Use as Body"), make)
