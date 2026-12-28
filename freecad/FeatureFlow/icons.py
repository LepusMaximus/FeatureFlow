# SPDX-License-Identifier: LGPL-2.1-or-later
"""Modern icons: always in FeatureFlow's own bars, and in all of FreeCAD together with
a FeatureFlow theme. Nothing is stored in FreeCAD's settings."""
import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import settings

ROOT = os.path.join(os.path.dirname(__file__), "resources", "modern").replace(os.sep, "/")
_cache = {}
_probe = None


def variant():
    """The set that is readable on the current background; empty for FreeCAD's icons."""
    if not settings.get("Icons"):
        return ""
    # Ask a real label: themes are style sheets, which the application's palette ignores.
    global _probe
    if _probe is None:
        _probe = QtWidgets.QLabel(Gui.getMainWindow())
        _probe.hide()
    _probe.ensurePolished()
    text = _probe.palette().color(QtGui.QPalette.WindowText)
    return "Dark" if text.lightness() > 128 else "Light"


def icon(*names):
    """The first of these names that has a modern icon, else FreeCAD's icon of the last."""
    style = variant()
    key = (style, names)
    if key not in _cache:
        found = None
        for name in names if style else ():
            path = f"{ROOT}/{style}/{name}.svg"
            if name and os.path.exists(path):
                found = QtGui.QIcon(path)
                break
        if found is None and names[-1]:
            found = Gui.getIcon(names[-1])
        _cache[key] = found or QtGui.QIcon()
    return _cache[key]


def install():
    """With a FeatureFlow theme, let FreeCAD find these icons before its own.

    Runs at startup, because FreeCAD keeps every icon it has loaded once.
    """
    theme = App.ParamGet("User parameter:BaseApp/Preferences/MainWindow").GetString("Theme")
    if not settings.get("Icons") or theme not in ("FeatureFlow Dark", "FeatureFlow Light"):
        return
    folder = f"{ROOT}/{theme.split()[1]}"
    paths = QtCore.QDir.searchPaths("icons")
    if folder not in paths:
        QtCore.QDir.setSearchPaths("icons", [folder] + paths)
    QtCore.QTimer.singleShot(0, lambda: _renew(folder))


def _renew(folder):
    """Buttons whose icons FreeCAD loads before any addon."""
    for name, pixmap in (("Std_Refresh", "view-refresh"), ("Std_Measure", "umf-measurement")):
        command = Gui.Command.get(name)
        for action in command.getAction() if command else []:
            action.setIcon(QtGui.QIcon(f"{folder}/{pixmap}.svg"))
