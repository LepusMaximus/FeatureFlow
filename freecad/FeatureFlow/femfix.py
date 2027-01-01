# SPDX-License-Identifier: LGPL-2.1-or-later
"""FreeCAD's FEM tools work from the ribbon: solvers are found, and it is said when one is missing.

Without this, FreeCAD 1.1 looks for solvers only where a terminal would, which a program started
from the Dock does not know. It waits forever for one that is not there, and CalculiX refuses
file names that the system's folder for temporary files makes too long.
"""
import functools
import os
import shutil
import sys

import FreeCAD as App
from PySide import QtCore, QtWidgets

from .catalog import N, tr

NEEDS = {"Fem::SolverElmer": ("ElmerGrid", "ElmerSolver"), "Fem::SolverCalculiX": ("Calculix",),
         "Fem::SolverMystran": ("Mystran",), "Fem::SolverZ88": ("Z88",)}
NAMES = {"Calculix": "CalculiX", "ElmerGrid": "Elmer", "ElmerSolver": "Elmer"}
HOW = {
    "Elmer": N("With Homebrew, type this in the Terminal: {}"),
    "other": N("Download it from {}, then choose the program in FreeCAD's preferences under FEM."),
}
SITES = {"Elmer": "elmerfem.org", "Mystran": "mystran.com", "Z88": "z88.de",
         "CalculiX": "calculix.de"}
BREW = "brew install elmercsc/elmerfem/elmer"
LONGEST = 127  # letters in the name of a file for CalculiX
_box = None


def folders():
    """Where solvers are usually installed."""
    home = App.getHomePath()
    out = [os.path.join(home, "bin"), home, os.path.dirname(sys.executable)]
    if sys.platform == "darwin":
        out += ["/opt/homebrew/bin", os.path.expanduser("~/.homebrew/bin"), "/usr/local/bin",
                "/opt/local/bin", "/Applications/ElmerGUI.app/Contents/bin"]
    elif sys.platform == "win32":
        for root in filter(None, (os.environ.get(k) for k in ("ProgramFiles", "ProgramW6432"))):
            out += [os.path.join(root, n, "bin") for n in (
                os.listdir(root) if os.path.isdir(root) else ()) if n.startswith("Elmer")]
    else:
        out += ["/usr/bin", "/usr/local/bin", "/opt/elmer/bin", os.path.expanduser("~/.local/bin")]
    return out


def find(settings, name):
    """The program of a solver, or None."""
    if name not in settings._SOLVER_PARAM:
        return None
    one = settings._SOLVER_PARAM[name]
    wanted = one.param_group.GetString(one.custom_path)
    return (shutil.which(wanted) if wanted else None) or shutil.which(one.default) or shutil.which(
        one.default, path=os.pathsep.join(folders()))


def missing(solver):
    """The name of the solver that is not installed, or an empty text."""
    from femsolver import settings

    lacking = [n for n in NEEDS.get(solver.Proxy.Type, ()) if find(settings, n) is None]
    return NAMES.get(lacking[0], lacking[0]) if lacking else ""


def tell(name):
    """Says how to get a solver; the window does not hold anything up."""
    global _box
    text = tr("This study needs the solver {}, which is not installed.").format(name)
    if name == "Elmer" and sys.platform == "darwin":
        how = tr(HOW["Elmer"]).format(BREW)
    else:
        how = tr(HOW["other"]).format(SITES.get(name, name))
    App.Console.PrintWarning(f"{text} {how}\n")
    if not App.GuiUp:
        return
    import FreeCADGui as Gui

    _box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Information, "FeatureFlow", text,
                                 QtWidgets.QMessageBox.Ok, Gui.getMainWindow())
    _box.setInformativeText(how)
    _box.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
    _box.setModal(False)
    _box.show()


def apply():
    """Puts the repairs in place, once."""
    try:
        from femsolver import run, settings
        from femsolver.calculix import calculixtools
    except ImportError:  # another version of FreeCAD, or one without FEM
        return
    if hasattr(run, "_featureflow"):
        return
    run._featureflow = True
    get, start = settings.get_binary, run.run_fem_solver

    @functools.wraps(get)
    def get_binary(name, silent=False):
        return find(settings, name) or get(name, silent)

    @functools.wraps(start)
    def run_fem_solver(solver, working_dir=None, blocking=False):
        name = missing(solver)
        if name:
            return tell(name)
        return start(solver, working_dir, blocking)

    settings.get_binary, run.run_fem_solver = get_binary, run_fem_solver
    _old_heat(run)
    for module in (calculixtools, getattr(run, "elmertools", None)):
        for name in ("CalculiXTools", "ElmerTools"):
            if module is not None and name in vars(module):
                _in_colour(getattr(module, name))
    _old_in_colour()
    tools = getattr(calculixtools, "CalculiXTools", None)
    if tools is None:
        return
    compute = tools.compute

    @functools.wraps(compute)
    def short(self):
        # It runs in the folder of the file, so the plain name is enough.
        folder = self.obj.WorkingDirectory
        if len(os.path.join(folder, self.input_deck).encode()) <= LONGEST:
            return compute(self)
        process = self.process
        self.process = _Plain(process, folder)
        try:
            compute(self)
        finally:
            self.process = process
        return process

    tools.compute = short


def _old_heat(run):
    """Elmer after 26.2 has a new heat solver that ends with FreeCAD's settings for bubbles and
    for flow in a part of the model. It keeps the old one for that; older versions ignore it."""
    tools = getattr(getattr(run, "elmertools", None), "ElmerTools", None)
    if tools is None:
        return
    prepare = tools.prepare

    @functools.wraps(prepare)
    def prepared(self):
        prepare(self)
        with open(self.model_file, encoding="utf-8") as file:
            text = file.read()
        line = '  Procedure = File "HeatSolve" "HeatSolver"\n'
        if line in text and "Legacy Assembly" not in text:
            with open(self.model_file, "w", encoding="utf-8") as file:
                file.write(text.replace(line, "  Legacy Assembly = Logical True\n" + line))

    tools.prepare = prepared


def _in_colour(tools):
    """A new result shows its colours at once. FreeCAD chooses the field before the result has
    any, so that it stays grey, and the mesh and the part lie over it."""
    load = tools._load_vtk_results

    @functools.wraps(load)
    def loaded(self):
        before = {o.Name for o in self.obj.Results}
        load(self)
        new = [o for o in self.obj.Results
               if o.Name not in before and o.isDerivedFrom("Fem::FemPostPipeline")]
        if new and App.GuiUp:
            show(new[0], self._get_default_field(), self.analysis)

    tools._load_vtk_results = loaded


def _old_in_colour():
    """The same for FreeCAD's older way to CalculiX, which most examples take."""
    from femtools import ccxtools

    load = ccxtools.FemToolsCcx.load_results

    def results(analysis):
        return [o for o in analysis.Group if o.isDerivedFrom("Fem::FemPostPipeline")]

    @functools.wraps(load)
    def loaded(self):
        before = {o.Name for o in results(self.analysis)}
        load(self)
        new = [o for o in results(self.analysis) if o.Name not in before]
        if new and App.GuiUp:
            heat = self.solver.AnalysisType == "thermomech"
            show(new[0], "Temperature" if heat else "Displacement", self.analysis)

    ccxtools.FemToolsCcx.load_results = loaded


def show(result, field, analysis):
    """Shows a result in the colours of a field, without the mesh and the part over it."""
    from femtools import membertools

    result.recompute()
    view = result.ViewObject
    if view.Field == "None" and field != "None":
        name = next((f for f in view.getEnumerationsOfProperty("Field")
                     if f.lower().startswith(field.lower())), None)
        if name:
            view.Field = name
    if view.Field == "None":
        return
    for mesh in membertools.get_member(analysis, "Fem::FemMeshObject"):
        mesh.ViewObject.Visibility = False
        part = getattr(mesh, "Shape", None)  # the part that the mesh was made of
        if isinstance(part, App.DocumentObject):
            part.ViewObject.Visibility = False


class _Plain:
    """A process that gets file names without their folder."""

    def __init__(self, process, folder):
        self._process, self._folder = process, os.path.join(folder, "")

    def __getattr__(self, name):
        return getattr(self._process, name)

    def start(self, program, arguments):
        self._process.start(program, [a.removeprefix(self._folder) for a in arguments])
