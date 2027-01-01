# SPDX-License-Identifier: LGPL-2.1-or-later
"""Write FreeCAD's icons to a folder, for build_icons.py. Run it with a fresh profile:

    FREECAD_USER_HOME=<empty folder> freecad tools/export_icons.py
    (the folder is taken from ICON_FOLDER)
"""
import os
import pathlib

import FreeCADGui as Gui
from PySide import QtCore

TARGET = pathlib.Path(os.environ["ICON_FOLDER"])
WORKBENCHES = ("PartDesign", "Sketcher", "Assembly", "Part", "TechDraw", "Surface", "Spreadsheet",
               "Inspection", "Draft", "Mesh", "Fem")


def export():
    for name in WORKBENCHES:  # each one brings its icons along
        Gui.activateWorkbench(name + "Workbench")
    done = set()
    for root in QtCore.QDir.searchPaths("icons"):
        root = root.rstrip("/")
        if not root.startswith(":"):
            continue
        files = QtCore.QDirIterator(root, ["*.svg"], QtCore.QDir.Files,
                                    QtCore.QDirIterator.Subdirectories)
        while files.hasNext():
            path = files.next()
            name = path[len(root) + 1:]
            if name in done:
                continue
            done.add(name)
            source = QtCore.QFile(path)
            if source.open(QtCore.QIODevice.ReadOnly):
                target = TARGET / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(bytes(source.readAll().data()))
    print(len(done), "icons")
    os._exit(0)


QtCore.QTimer.singleShot(2000, export)
