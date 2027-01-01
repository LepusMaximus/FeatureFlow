# SPDX-License-Identifier: LGPL-2.1-or-later
"""The addon's own settings, apart from FreeCAD's preferences."""
import FreeCAD as App

_GROUP = App.ParamGet("User parameter:BaseApp/Preferences/Mod/FeatureFlow")
DEFAULTS = {"Keys": True, "Mouse": False, "AutoTab": True, "Labels": True,
            "Relations": True, "Corner": True, "Dimension": True, "Icons": True,
            "Toolbars": True, "Tasks": True,
            "Clashes": True, "AxisDrag": True, "CellLog": True,
            "KeepNames": True, "ClaudeReady": False}


def get(name):
    return _GROUP.GetBool(name, DEFAULTS[name])


def put(name, value):
    _GROUP.SetBool(name, bool(value))
