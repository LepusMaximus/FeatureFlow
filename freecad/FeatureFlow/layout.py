# SPDX-License-Identifier: LGPL-2.1-or-later
"""Tidies FreeCAD's window during a FeatureFlow session and puts it back afterwards.

Toolbars whose commands the command bar already has are shrunk to nothing, not hidden:
FreeCAD stores which toolbars are visible, so hiding them would change the user's setup.

A task panel floating over the 3D view moves to the left, beside the model tree. FreeCAD
keeps the list of floating panels in its window layout and follows a change of it. The
original list is remembered in the addon's own settings, so it returns after a crash too.
"""
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import settings

Qt = QtCore.Qt
WIDTH = 390  # of the task panel, so that FreeCAD's texts are not cut off
LIST_HEIGHT = 90  # the least for the lists in the sketch panel
DOUBLES = {
    "File", "Edit", "Workbench",
    "View", "Individual Views", "Structure", "Help", "Sketcher", "Edit Mode", "Geometries",
    "Constraints", "Sketcher Tools", "B-Spline Tools", "Visual Helpers", "Sketcher Edit Tools",
    "Part Design Helper Features", "Part Design Modeling Features",
    "Part Design Dress-Up Features", "Part Design Transformation Features",
    "Assembly", "Assembly Joints",
}
FREECAD = {"Macro", "Clipboard", "Navigation", "Measure"}  # shown only when the user wants them
GUESTS = 3  # other addons' bars with up to this many buttons move into the command bar
_FLOATING = App.ParamGet("User parameter:BaseApp/MainWindow/DockWindows/OverlayRight")
_OWN = App.ParamGet("User parameter:BaseApp/Preferences/Mod/FeatureFlow")
_KEY = "FloatingPanels"  # the original list while the task panel is moved


def _names(text):
    return [n for n in text.split(",") if n]


def put_back():
    """Let the task panel float again, unless the user has already done so."""
    original = _OWN.GetString(_KEY)
    if not original:
        return
    _OWN.RemString(_KEY)
    now = _names(_FLOATING.GetString("Widgets"))
    if "Tasks" not in now:
        before = _names(original)
        _FLOATING.SetString(
            "Widgets", ",".join(before + [n for n in now if n not in before]) + ",")


class Layout(QtCore.QObject):
    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._shrunk = []  # (toolbar, minimum size, maximum size)
        self._adopted = []  # toolbars of other addons, whose buttons the command bar shows
        self._corner = None
        self._busy = self._widened = False
        self._width = None  # of the left panels, before the session
        self._running = False
        window.workbenchActivated.connect(self._tidy)
        window.mainWindowClosed.connect(self.stop)  # sent before FreeCAD saves its layout

    def start(self):
        self._running = True
        if self._corner is None:  # the left panels reach down beside the report view
            self._corner = self._window.corner(Qt.BottomLeftCorner)
            self._window.setCorner(Qt.BottomLeftCorner, Qt.LeftDockWidgetArea)
            model = self._model()
            self._width = model.width() if model else None
        self.apply()

    def stop(self):
        if not self._running:
            return
        self._running = False
        self._restore_toolbars()
        put_back()
        self._window.setCorner(Qt.BottomLeftCorner, self._corner)
        self._corner = None
        if self._width is not None:
            width, self._width = self._width, None
            self._narrow(width)
            # again once the task panel, which needs more room, floats
            QtCore.QTimer.singleShot(400, lambda: self._narrow(width))

    def _narrow(self, width):
        model = self._model()
        if model and not self._running:
            self._window.resizeDocks([model], [width], Qt.Horizontal)

    def apply(self):
        if not self._running:
            return
        if settings.get("Toolbars"):
            self._tidy()
        else:
            self._restore_toolbars()
        if settings.get("Tasks"):
            self._tasks_to_the_left()
        else:
            put_back()

    def refresh(self):
        """The model tree returns when a task ends, as FreeCAD does not always do itself."""
        self._adopt()  # some addons add their bar late
        busy = bool(Gui.Control.activeDialog())
        if self._busy and not busy:
            self.show_model()
        if busy != self._busy:
            self._widened = False
        self._busy = busy
        if busy and settings.get("Tasks"):
            self._fit()

    def _to_front(self, dock):
        dock.raise_()
        # Qt ignores that while a macOS focus ring lies on top, so choose the tab as well.
        names = {d.windowTitle() for d in [dock, *self._window.tabifiedDockWidgets(dock)]}
        for bar in self._window.findChildren(QtWidgets.QTabBar, options=Qt.FindDirectChildrenOnly):
            tabs = [bar.tabText(i) for i in range(bar.count())]
            if dock.windowTitle() in tabs and names.issuperset(tabs):
                bar.setCurrentIndex(tabs.index(dock.windowTitle()))

    def show_model(self):
        """Bring the model tree in front of an empty task panel."""
        tasks, model = self._dock("Tasks"), self._model()
        if (tasks and model and not Gui.Control.activeDialog()
                and model in self._window.tabifiedDockWidgets(tasks)):
            self._to_front(model)

    def _fit(self):
        """Show the whole task without scrolling, if shorter lists make that possible."""
        tasks = self._dock("Tasks")
        if not tasks or not tasks.isVisible():
            return
        if not self._widened and tasks.width() < WIDTH and self._model():
            self._window.resizeDocks([tasks], [WIDTH], Qt.Horizontal)
        # Qt can leave an empty tab bar behind, seen as a dark line below the tabs.
        for bar in self._window.findChildren(QtWidgets.QTabBar, options=Qt.FindDirectChildrenOnly):
            if not bar.count() and bar.isVisible():
                bar.hide()
        self._widened = True  # once per task, the user may choose another width
        for area in tasks.findChildren(QtWidgets.QScrollArea):
            too_much = area.verticalScrollBar().maximum()
            lists = [w for name in ("listWidgetConstraints", "listWidgetElements")
                     for w in area.findChildren(QtWidgets.QListWidget, name) if w.isVisible()]
            if not too_much or not lists:
                continue
            spare = [max(0, w.height() - LIST_HEIGHT) for w in lists]
            for w, room in zip(lists, spare):
                cut = -(-too_much * room // max(1, sum(spare)))
                w.setMaximumHeight(max(LIST_HEIGHT, w.height() - cut))

    # --- toolbars ----------------------------------------------------------
    def _tidy(self, _workbench=""):
        if not self._running or not settings.get("Toolbars"):
            return
        done = [bar for bar, _low, _high in self._shrunk]
        for bar in self._window.findChildren(QtWidgets.QToolBar):
            if bar.objectName() in DOUBLES and bar not in done:
                self._shrink(bar)
        self._adopt()

    def _shrink(self, bar):
        self._shrunk.append((bar, bar.minimumSize(), bar.maximumSize()))
        bar.setFixedSize(0, 0)

    def _adopt(self):
        """Other addons' small bars would keep a whole row above the command bar."""
        if not self._running or not settings.get("Toolbars"):
            return
        try:
            native = Gui.activeWorkbench().listToolbars()
        except Exception:
            return
        for bar in self._window.findChildren(
                QtWidgets.QToolBar, options=Qt.FindDirectChildrenOnly):
            name = bar.objectName()
            if (not name or name in DOUBLES or name in native or name in FREECAD
                    or bar in self._adopted or bar.isHidden()):
                continue
            actions = [a for a in bar.actions() if not a.isSeparator()]
            if 0 < len(actions) <= GUESTS and not any(
                    isinstance(a, QtWidgets.QWidgetAction) for a in actions):
                self._adopted.append(bar)
                self._shrink(bar)

    def guests(self):
        """The buttons of the adopted bars, without those that are switched off."""
        found = []
        for bar in list(self._adopted):
            try:
                if not bar.isHidden():
                    found += [a for a in bar.actions() if a.isVisible() and not a.isSeparator()]
            except RuntimeError:  # its addon has deleted it
                self._adopted.remove(bar)
        return found

    def _restore_toolbars(self):
        for bar, low, high in self._shrunk:
            try:
                bar.setMinimumSize(low)
                bar.setMaximumSize(high)
            except RuntimeError:  # deleted meanwhile
                pass
        self._shrunk, self._adopted = [], []
        self._window.layout().activate()  # FreeCAD may save the layout right away

    # --- task panel --------------------------------------------------------
    def _dock(self, name):
        return self._window.findChild(QtWidgets.QDockWidget, name)

    def _model(self):
        """The model tree's dock, if it is on the left."""
        for name in ("Model", "Tree view"):
            dock = self._dock(name)
            if (dock and dock.isVisible() and not dock.isFloating()
                    and self._window.dockWidgetArea(dock) == Qt.LeftDockWidgetArea):
                return dock
        return None

    def _tasks_to_the_left(self):
        floating = _names(_FLOATING.GetString("Widgets"))
        if "Tasks" not in floating or not self._model():
            return
        _OWN.SetString(_KEY, ",".join(floating))
        _FLOATING.SetString("Widgets", "".join(n + "," for n in floating if n != "Tasks"))
        # FreeCAD follows after 100 ms
        QtCore.QTimer.singleShot(200, lambda: self._place(10))

    def _place(self, tries):
        tasks, model = self._dock("Tasks"), self._model()
        if not self._running or not _OWN.GetString(_KEY) or not tasks or not model:
            return
        if self._window.dockWidgetArea(tasks) == Qt.NoDockWidgetArea:  # still floating
            if tries:
                QtCore.QTimer.singleShot(100, lambda: self._place(tries - 1))
            return
        self._window.tabifyDockWidget(model, tasks)
        self._to_front(tasks if Gui.Control.activeDialog() else model)
