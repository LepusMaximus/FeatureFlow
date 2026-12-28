# SPDX-License-Identifier: LGPL-2.1-or-later
import os

import FreeCADGui

from freecad.FeatureFlow.icons import install as install_icons

_ICON = os.path.join(os.path.dirname(__file__), "resources", "icons", "FeatureFlow.svg")


class FeatureFlowWorkbench(FreeCADGui.Workbench):
    MenuText = "FeatureFlow"
    ToolTip = "Feature-based workflow for users coming from SolidWorks"
    Icon = _ICON

    def Initialize(self):
        from . import commands

        commands.setup(self)

    def Activated(self):
        from . import controller

        controller.instance().activate()

    def Deactivated(self):
        from . import controller

        controller.instance().deactivate()

    def GetClassName(self):
        return "Gui::PythonWorkbench"


install_icons()
FreeCADGui.addWorkbench(FeatureFlowWorkbench())
