# SPDX-License-Identifier: LGPL-2.1-or-later
"""Ties the parts together and limits every effect to FeatureFlow's own session.

A session lasts while the workbench is active. FreeCAD itself moves to Sketcher or
Part Design to edit an object and comes back; the session continues through that.
"""
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

from . import (claude_link, corner, dimension, drawdims, drawing, drawlayout, drawtool, icons,
               layout, mates, printpanel, relationbar, ribbon, robotpanel, settings, sheet, simpanel,
               simulation, workflow)
from .catalog import tr
from .keys import KeyFilter

Qt = QtCore.Qt
MOUSE_STYLE = "Gui::SolidWorksNavigationStyle"


class _EditObserver:
    def __init__(self, owner):
        self._owner = owner

    def slotInEdit(self, vobj):
        self._owner.edit_started(getattr(vobj, "Object", None))

    def slotResetEdit(self, vobj):
        self._owner.edit_ended(getattr(vobj, "Object", None))


class Controller:
    def __init__(self):
        self.window = Gui.getMainWindow()
        self.ribbon = None
        self.running = False
        self.workbench_active = False
        self._mouse = []  # (view, original style)
        self.relation_bar = relationbar.RelationBar(self.window)
        self.dimension = dimension.DimensionHelper(self.window)
        self.corner = corner.ConfirmationCorner(self.window)
        self.layout = layout.Layout(self.window)
        self.claude = claude_link.Link(self.window)
        self.keeper = drawdims.Keeper()
        self.tool = drawtool.Tool(self.window)
        self.right_click = drawlayout.RightClick(
            lambda: self.tool.running() or self.relation_bar.tool_running())
        self._sheet = False  # whether the open sketch was started from the sheet metal tab
        self._panel = None  # of the simulation; made when its tab is opened first
        self._robots = None  # the panel for robots, likewise
        self._printing = None  # and that of the print check
        self._page = None
        self._observer = _EditObserver(self)
        self._documents = workflow.NewDocuments()
        ctrl, none = Qt.ControlModifier, Qt.NoModifier
        run = lambda name: lambda: Gui.runCommand(name)
        self.actions = {
            (Qt.Key_S, none): self.show_shortcut_bar,
            (Qt.Key_Space, none): self.show_views,
            (Qt.Key_F, none): run("Std_ViewFitAll"),
            (Qt.Key_B, ctrl): self.rebuild,
            (Qt.Key_1, ctrl): run("Std_ViewFront"),
            (Qt.Key_2, ctrl): run("Std_ViewRear"),
            (Qt.Key_3, ctrl): run("Std_ViewLeft"),
            (Qt.Key_4, ctrl): run("Std_ViewRight"),
            (Qt.Key_5, ctrl): run("Std_ViewTop"),
            (Qt.Key_6, ctrl): run("Std_ViewBottom"),
            (Qt.Key_7, ctrl): run("Std_ViewIsometric"),
            (Qt.Key_8, ctrl): workflow.normal_to,
        }
        self.keys = KeyFilter(self.window, self.actions)
        self.timer = QtCore.QTimer(self.window)
        self.timer.setInterval(400)
        self.timer.timeout.connect(self._tick)

    # --- session -----------------------------------------------------------
    def activate(self):
        self.workbench_active = True
        if not self.running:
            self.running = True
            Gui.addDocumentObserver(self._observer)
            App.addDocumentObserver(self._documents)
            self.keeper.start()
            Gui.Selection.addObserver(self.relation_bar)
            self.timer.start()
            if settings.get("Keys"):
                self.keys.start()
            if settings.get("Dimension"):
                self.dimension.start()
        self._show_ribbon()
        self.layout.start()
        self.ribbon.show_guests(self.layout.guests())

    def deactivate(self):
        self.workbench_active = False
        # Wait: FreeCAD may only be moving to another workbench to edit an object.
        QtCore.QTimer.singleShot(0, self._stop_if_left)

    def _stop_if_left(self):
        if self.running and not self.workbench_active and not self._editing():
            self._stop()

    @staticmethod
    def _editing():
        gui_doc = Gui.ActiveDocument
        return bool(Gui.Control.activeDialog() or (gui_doc and gui_doc.getInEdit()))

    def _stop(self):
        self.claude.stop()
        if self._panel is not None:
            self._panel.shut_down()
        if self._robots is not None:
            self._robots.shut_down()
        if self._printing is not None:
            self._printing.shut_down()
        self.running = False
        workflow.cancel_pending()
        Gui.removeDocumentObserver(self._observer)
        App.removeDocumentObserver(self._documents)
        self.keeper.stop()
        self.tool.stop()
        self.right_click.leave(drawing.page_widget())
        sheet.stop()
        Gui.Selection.removeObserver(self.relation_bar)
        self.relation_bar.dismiss()
        self.corner.hide()
        self.dimension.stop()
        self.timer.stop()
        self.keys.stop()
        self._restore_mouse()
        self.layout.stop()
        if self.ribbon:
            self.ribbon.hide()

    # --- simulation --------------------------------------------------------
    def simulating(self):
        return self._panel is not None and self._panel.isVisible()

    def simulation(self):
        if self._panel is None:
            self._panel = simpanel.Panel(self.window, self)
        return self._panel

    def robots(self):
        """The panel for robots, opened with its tab."""
        if self._robots is None:
            self._robots = robotpanel.Panel(self.window, self)
        if not self._robots.isVisible() and self.running:
            self.ribbon.show_tab("robot")
            self._robots.open()
        return self._robots

    def guiding(self):
        return self._robots is not None and self._robots.isVisible()

    def printing(self):
        """The panel of the print check, opened with its tab."""
        if self._printing is None:
            self._printing = printpanel.Panel(self.window, self)
        if not self._printing.isVisible() and self.running:
            self.ribbon.show_tab("print")
            self._printing.open()
        return self._printing

    def preparing(self):
        return self._printing is not None and self._printing.isVisible()

    def tab_changed(self, key):
        """The panel belongs to its tab."""
        sheet.stop()
        if key == "simulation" and self.running:
            self.simulation().open()
        elif self.simulating():
            self._panel.close_panel()
            self.relation_bar.dismiss()
        if key in ("simulation", "fem") and self.running:
            simulation.activate()  # FreeCAD's own FEM tools add to the active analysis
        if key == "robot" and self.running:
            if self._robots is None:
                self._robots = robotpanel.Panel(self.window, self)
            self._robots.open()
        elif self.guiding():
            self._robots.close_panel()
        if key == "print" and self.running:
            if self._printing is None:
                self._printing = printpanel.Panel(self.window, self)
            self._printing.open()
        elif self.preparing():
            self._printing.close_panel()

    def _show_ribbon(self):
        if self.ribbon is None:
            self.ribbon = ribbon.Ribbon(self.window, self)
            self.window.addDockWidget(Qt.TopDockWidgetArea, self.ribbon)
        self.ribbon.show()
        self.tab_changed(self.ribbon.current())

    # --- context -----------------------------------------------------------
    def _auto_tab(self, key):
        if self.ribbon and settings.get("AutoTab"):
            self.ribbon.show_tab(key)

    def edit_started(self, obj):
        if workflow.is_sketch(obj):
            self.corner.sketch_opened(obj)
            self._sheet = self.ribbon is not None and self.ribbon.current() == "sheet"
            self._auto_tab("sketch")
        elif obj is None:  # an assembly does not name its object; ask once it is open
            QtCore.QTimer.singleShot(0, self._assembly_started)

    def _assembly_started(self):
        assembly = mates.active_assembly()
        if assembly is not None:
            self._auto_tab("assembly")
            mates.refresh(assembly)

    def edit_ended(self, obj):
        self.relation_bar.dismiss()
        self.corner.hide()
        if workflow.is_sketch(obj):
            self.corner.sketch_closed()
            self._auto_tab("sheet" if self._sheet else "features")
            workflow.sketch_left(obj)

    def _on_page(self):
        return drawing.page_widget() is not None

    def context(self):
        if workflow.edited_sketch():
            return "sketch"
        if self._on_page():
            return "drawing"
        if self.simulating():
            return "simulation"
        if self.guiding():
            return "robot"
        if self.preparing():
            return "print"
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if hasattr(view, "getActiveObject") and view.getActiveObject("assembly"):
            return "assembly"
        if self.ribbon and self.ribbon.current() == "sheet" and sheet.available():
            return "sheet"
        return "features"

    def _tick(self):
        self._stop_if_left()
        if not self.running:
            return
        self.layout.refresh()
        sheet.check()
        if not self.window.isActiveWindow():
            return
        if not Gui.Control.activeDialog() and not workflow.edited_sketch():
            workflow.cancel_pending()  # the plane selection was cancelled
        if self.relation_bar.isVisible() and self.relation_bar.tool_running():
            self.relation_bar.dismiss()
        page = self._on_page()
        self.tool.check()
        if page != self._page:
            if page:
                self._auto_tab("drawing")
                self.keeper.page_shown()
            elif self._page and self.ribbon.current() == "drawing":
                self._auto_tab("features")
            self._page = page
        if page:
            widget = drawing.page_widget()
            if widget is not None:
                self.right_click.watch(widget)
            self.keeper.tick(self.relation_bar.tool_running())
        if self.ribbon.icon_variant != icons.variant():  # another theme was chosen
            self._renew_ribbon()
        if self.simulating():
            self._panel.refresh()
        if self.guiding():
            self._robots.refresh()
        if self.preparing():
            self._printing.refresh()
        self.ribbon.show_guests(self.layout.guests())
        self.ribbon.refresh()
        self.corner.refresh()
        if settings.get("Mouse"):
            self._apply_mouse()

    # --- mouse: per view only, the preference stays as it is -----------------
    def _apply_mouse(self):
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if not hasattr(view, "setNavigationType"):
            return
        style = view.getNavigationType()
        if style != MOUSE_STYLE:
            self._mouse.append((view, style))
            view.setNavigationType(MOUSE_STYLE)

    def _restore_mouse(self):
        for view, style in reversed(self._mouse):
            try:
                view.setNavigationType(style)
            except Exception:  # the view was closed meanwhile
                pass
        self._mouse = []

    def rebuild(self):
        Gui.runCommand("Std_Refresh")
        assembly = mates.active_assembly()
        if assembly is not None:
            mates.refresh(assembly)

    # --- pop-ups -----------------------------------------------------------
    def show_shortcut_bar(self):
        return ribbon.shortcut_bar(self.window, self.context())

    def show_views(self):
        return ribbon.view_popup(self.window)

    def show_options(self):
        dialog = QtWidgets.QDialog(self.window)
        dialog.setWindowTitle(tr("FeatureFlow Options"))
        layout = QtWidgets.QVBoxLayout(dialog)
        boxes = {}
        for name, text in (
            ("Keys", tr("Familiar CAD keys (S, F, Space, Ctrl+1 to Ctrl+8, Ctrl+B)")),
            ("Mouse", tr("Rotate, move and zoom with the middle mouse button")),
            ("AutoTab", tr("Switch tabs automatically")),
            ("Relations", tr("Show fitting relations, mates and dimensions beside the pointer")),
            ("Dimension", tr("Dimension circles from their centers, enter values beside the pointer")),
            ("Corner", tr("Show accept and cancel at the top right of the 3D view")),
            ("Toolbars", tr("Hide FreeCAD's toolbars that the command bar replaces")),
            ("Tasks", tr("Show the task panel on the left at full height")),
            ("Labels", tr("Show text below icons")),
            ("KeepNames", tr("New files: fillets keep their edges when a dimension changes")),
            ("Icons", tr("Modern icons (with a FeatureFlow theme in all of FreeCAD, after a restart)")),
        ):
            boxes[name] = QtWidgets.QCheckBox(text)
            boxes[name].setChecked(settings.get(name))
            layout.addWidget(boxes[name])
        theme = QtWidgets.QPushButton(tr("Choose theme (FeatureFlow Dark or Light)"))
        theme.setAutoDefault(False)
        theme.clicked.connect(lambda: Gui.showPreferences("General", 0))
        layout.addWidget(theme)
        note = QtWidgets.QLabel(
            tr("These settings apply only while FeatureFlow is active."))
        layout.addWidget(note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            for name, box in boxes.items():
                settings.put(name, box.isChecked())
            self.apply_settings()

    def apply_settings(self):
        if not self.running:
            return
        self.keys.start() if settings.get("Keys") else self.keys.stop()
        self.dimension.start() if settings.get("Dimension") else self.dimension.stop()
        if not settings.get("Mouse"):
            self._restore_mouse()
        self.layout.apply()
        self._renew_ribbon()

    def _renew_ribbon(self):
        tab = self.ribbon.current()
        self.window.removeDockWidget(self.ribbon)
        self.ribbon.deleteLater()
        self.ribbon = None
        self._show_ribbon()
        self.ribbon.show_tab(tab)


_instance = None


def instance():
    global _instance
    if _instance is None:
        _instance = Controller()
    return _instance
