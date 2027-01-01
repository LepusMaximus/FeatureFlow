# SPDX-License-Identifier: LGPL-2.1-or-later
"""The library: everything that can stand around a robot, in one window with pictures."""
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import cellparts, icons
from .catalog import N, tr
from .simpanel import _quiet

Qt = QtCore.Qt
GROUPS = [  # title, [(kind, icon, what it does)]
    (N("Conveying"), [
        ("belt", "belt", N("Brings parts or takes them away")),
        ("table", "table", N("Carries parts from station to station, in steps")),
        ("cover", "cover", N("A tunnel over a belt"))]),
    (N("Sensors and cameras"), [
        ("light", "light", N("Stops a belt as soon as something comes")),
        ("camera", "stand", N("Looks down on a belt and finds the parts"))]),
    (N("Parts"), [
        ("part", "piece", N("A flat part that the robot is to carry")),
        ("bush", "bush", N("A flange with a hub, as from a lathe")),
        ("carrier", "carrier", N("A plate or tray that carries parts"))]),
]


class Tile(QtWidgets.QToolButton):
    def __init__(self, kind, picture, about):
        super().__init__()
        title = tr(cellparts.KINDS[kind][0])
        self.kind, self.words = kind, f"{title} {tr(about)}".lower()
        self.setText(title)
        self.setIcon(icons.icon("FeatureFlow_Robot_" + picture))
        self.setIconSize(QtCore.QSize(44, 44))
        self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.setAutoRaise(True)
        self.setToolTip(f"<b>{title}</b><br>{tr(about)}")
        self.setFixedSize(128, 84)


class Library(QtWidgets.QDialog):
    def __init__(self, parent):
        super().__init__(parent, Qt.Tool)
        self.setObjectName("FeatureFlow_Library")
        self.setWindowTitle(tr("Library"))
        column = QtWidgets.QVBoxLayout(self)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText(tr("Search"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._find)
        column.addWidget(self.search)
        self.tiles, self.groups = {}, []
        for title, kinds in GROUPS:
            head = QtWidgets.QLabel(f"<b>{tr(title)}</b>")
            column.addWidget(head)
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(2)
            tiles = []
            for kind, picture, about in kinds:
                tile = Tile(kind, picture, about)
                tile.clicked.connect(lambda _=False, k=kind: self.take(k))
                row.addWidget(tile)
                tiles.append(tile)
                self.tiles[kind] = tile
            row.addStretch()
            column.addLayout(row)
            self.groups.append((head, tiles))
        column.addWidget(_quiet(tr("A click puts it where it suits the robot and what is there "
                                   "already. Sizes and place can be changed before and afterwards.")))
        column.addStretch()

    def _find(self, text):
        words = text.lower().split()
        for head, tiles in self.groups:
            for tile in tiles:
                tile.setVisible(all(w in tile.words for w in words))
            head.setVisible(any(not t.isHidden() for t in tiles))

    def take(self, kind):
        cellparts.insert(kind)


def open_():
    window = Gui.getMainWindow()
    for old in window.findChildren(QtWidgets.QDialog, "FeatureFlow_Library"):
        if old.isVisible():
            old.raise_()
            return old
        old.deleteLater()
    found = Library(window)
    found.show()
    return found
