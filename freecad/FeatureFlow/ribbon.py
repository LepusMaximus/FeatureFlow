# SPDX-License-Identifier: LGPL-2.1-or-later
"""Command bar with tabs, and the pop-ups for the S key and the space bar."""
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import catalog, claude_link, claude_tools, icons, settings, sheet
from .catalog import tr

Qt = QtCore.Qt


def _run(name):
    # Deferred, so a command that opens a dialog does not block the button.
    QtCore.QTimer.singleShot(0, lambda: Gui.runCommand(name))


def _icon(name):
    cmd = catalog.command(name)
    pixmap = cmd.getInfo().get("pixmap") if cmd else ""
    icon = icons.icon(name, pixmap)
    if icon.isNull():  # a few FreeCAD commands have none
        icon = icons.icon(name.split("_")[0] + "Workbench")
    return icon


def _tip(name, label):
    info = catalog.command(name).getInfo()
    native = info.get("menuText", "").replace("&", "")
    tip = info.get("toolTip", "")
    extra = "" if name.startswith("FeatureFlow_") else f"<br><i>FreeCAD: {native}</i>"
    return f"<b>{label}</b><br>{tip}{extra}"


def _two_lines(label):
    """Break at the space nearest to the middle."""
    spaces = [i for i, char in enumerate(label) if char == " "]
    if not spaces:
        return label
    at = min(spaces, key=lambda i: abs(i - len(label) / 2))
    return label[:at] + "\n" + label[at + 1:]


class CommandButton(QtWidgets.QToolButton):
    def __init__(self, item, labels=True, parent=None):
        super().__init__(parent)
        self.command = item[0]
        label = tr(item[1])
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setIcon(_icon(self.command))
        self.setIconSize(QtCore.QSize(28, 28))
        self.setToolTip(_tip(self.command, label))
        self.setAccessibleName(label)
        if labels:
            self.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            self.setText(_two_lines(label))
            self.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Expanding)
        self.clicked.connect(lambda: _run(self.command))
        self._children = []
        if len(item) > 2:
            menu = QtWidgets.QMenu(self)
            for name, text in item[2]:
                if catalog.command(name) is None:
                    continue
                action = menu.addAction(_icon(name), tr(text))
                action.triggered.connect(lambda _=False, n=name: _run(n))
                self._children.append((action, name))
            menu.aboutToShow.connect(self._refresh_menu)
            self.setMenu(menu)
            self.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)

    def _refresh_menu(self):
        for action, name in self._children:
            action.setEnabled(catalog.command(name).isActive())

    def refresh(self):
        active = catalog.command(self.command).isActive()
        # Keep the arrow reachable when only an alternative is available.
        if not active and self._children:
            active = any(catalog.command(n).isActive() for _a, n in self._children)
        if active != self.isEnabled():
            self.setEnabled(active)


def _buttons(items, labels):
    # Without the addon for sheet metal, its tab only offers to install it.
    left_out = "FeatureFlow_Sheet_install" if sheet.available() else "FeatureFlow_Sheet_"
    return [CommandButton(i, labels) for i in items if catalog.command(i[0])
            and (not i[0].startswith(left_out) or i[0] == "FeatureFlow_Sheet_install"
                 and not sheet.available())]


class ClaudeButton(QtWidgets.QToolButton):
    """Switches the connection to the Claude app on and off."""

    def __init__(self, link):
        super().__init__()
        self._link = link
        self.setCheckable(True)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setIcon(icons.icon("FeatureFlow_Claude"))
        self.setIconSize(QtCore.QSize(18, 18))
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
        menu = QtWidgets.QMenu(self)
        menu.addAction(tr("Open the Claude app")).triggered.connect(claude_link.open_app)
        menu.addAction(tr("Install the extension again")).triggered.connect(claude_link.install)
        self._python = menu.addAction(tr("Allow Python code"))
        self._python.setCheckable(True)
        self._python.triggered.connect(self._allow_python)
        menu.aboutToShow.connect(lambda: self._python.setChecked(claude_tools.python_allowed))
        self.setMenu(menu)
        self.clicked.connect(self._switch)
        link.changed.connect(self.refresh)
        self.refresh()

    def _switch(self):
        if self._link.is_on():
            self._link.stop()
        else:
            claude_link.connect(self._link)
        self.refresh()

    def _allow_python(self, wanted):
        claude_tools.python_allowed = wanted and claude_link.confirm_python()

    def refresh(self):
        on = self._link.is_on()
        self.setChecked(on)
        self.setText(tr("Claude connected") if on else "Claude")
        self.setMinimumWidth(0)
        self.setMinimumWidth(self.sizeHint().width() + 14)  # the arrow must not cover the text
        self.setToolTip(tr("Claude can see and change your open models. Click to disconnect.")
                        if on else tr("Build with the Claude app in this FreeCAD window"))


class Ribbon(QtWidgets.QDockWidget):
    def __init__(self, main_window, controller):
        super().__init__("FeatureFlow", main_window)
        self.setObjectName("FeatureFlow_CommandBar")
        self.setFeatures(QtWidgets.QDockWidget.NoDockWidgetFeatures)
        self.setAllowedAreas(Qt.TopDockWidgetArea)
        self.setTitleBarWidget(QtWidgets.QWidget(self))
        self._controller = controller
        self.icon_variant = icons.variant()
        self._pages = {}
        body = QtWidgets.QWidget(self)
        layout = QtWidgets.QVBoxLayout(body)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(0)

        head = QtWidgets.QHBoxLayout()
        self.tabs = QtWidgets.QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setUsesScrollButtons(False)
        self.tabs.setElideMode(Qt.ElideNone)
        self.tabs.setFocusPolicy(Qt.NoFocus)
        for key, title, _groups in catalog.TABS:
            self.tabs.setTabData(self.tabs.addTab(tr(title)), key)
        head.addWidget(self.tabs)
        head.addStretch()
        self._head_buttons = []
        for name, title in (
            ("Std_ViewFitAll", catalog.N("Zoom to Fit")),
            ("FeatureFlow_NormalTo", catalog.N("Normal To")),
            ("Std_DrawStyle", catalog.N("Display Style")),
            ("Std_Refresh", catalog.N("Rebuild")),
        ):
            if catalog.command(name):
                button = CommandButton((name, title), labels=False)
                button.setIconSize(QtCore.QSize(18, 18))
                if name == "Std_ViewFitAll":  # needed all the time, so with its name
                    button.setText(tr(title))
                    button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                head.addWidget(button)
                self._head_buttons.append(button)
        self.claude = ClaudeButton(controller.claude)
        head.addWidget(self.claude)
        views = QtWidgets.QToolButton()
        views.setAutoRaise(True)
        views.setFocusPolicy(Qt.NoFocus)
        views.setIcon(icons.icon("view-isometric"))
        views.setToolTip(tr("View Orientation (Space)"))
        views.clicked.connect(controller.show_views)
        head.addWidget(views)
        options = CommandButton(("FeatureFlow_Options", catalog.N("FeatureFlow Options")), False)
        options.setIconSize(QtCore.QSize(18, 18))
        head.addWidget(options)
        layout.addLayout(head)

        self.stack = QtWidgets.QStackedWidget()
        layout.addWidget(self.stack)
        self.setWidget(body)
        self.tabs.currentChanged.connect(self._show_page)
        self._show_page(0)

    def _show_page(self, index):
        key = self.tabs.tabData(index)
        if key not in self._pages:  # built on first use, which loads its module
            if key == "simulation":
                catalog.load("FEM")
            if key == "sheet":
                sheet.load()
            groups = catalog.TABS[index][2]
            self._pages[key] = self._build(
                groups[:1] if key == "sheet" and not sheet.available() else groups)
            self.stack.addWidget(self._pages[key])
        self.stack.setCurrentWidget(self._pages[key])
        self.refresh()
        self._controller.tab_changed(key)

    def _build(self, groups):
        page = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 2)
        row.setSpacing(1)
        labels = settings.get("Labels")
        first = True
        for group in groups:
            buttons = _buttons(group, labels)
            if not buttons:
                continue
            if not first:
                line = QtWidgets.QFrame()
                line.setFrameShape(QtWidgets.QFrame.VLine)
                line.setFrameShadow(QtWidgets.QFrame.Sunken)
                row.addWidget(line)
            first = False
            for button in buttons:
                row.addWidget(button)
        row.addStretch()
        area = QtWidgets.QScrollArea()  # narrow windows scroll instead of growing
        area.setWidget(page)
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.NoFrame)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        area.setFocusPolicy(Qt.NoFocus)
        area.setFixedHeight(page.sizeHint().height() + 4)
        return area

    def show_tab(self, key):
        for index in range(self.tabs.count()):
            if self.tabs.tabData(index) == key:
                self.tabs.setCurrentIndex(index)

    def current(self):
        return self.tabs.tabData(self.tabs.currentIndex())

    def refresh(self):
        page = self.stack.currentWidget()
        for button in page.findChildren(CommandButton) if page else []:
            button.refresh()
        for button in self._head_buttons:
            button.refresh()


def _popup(parent):
    frame = QtWidgets.QFrame(parent, Qt.Popup)
    frame.setObjectName("FeatureFlow_Popup")
    frame.setAttribute(Qt.WA_DeleteOnClose)
    frame.setFrameShape(QtWidgets.QFrame.StyledPanel)
    grid = QtWidgets.QGridLayout(frame)
    grid.setContentsMargins(4, 4, 4, 4)
    grid.setSpacing(2)
    return frame, grid


def _open_at_pointer(frame):
    frame.adjustSize()
    pos = QtGui.QCursor.pos()
    screen = QtGui.QGuiApplication.screenAt(pos) or QtGui.QGuiApplication.primaryScreen()
    area = screen.availableGeometry()
    x = min(max(pos.x() - frame.width() // 2, area.left()), area.right() - frame.width())
    y = min(max(pos.y() + 8, area.top()), area.bottom() - frame.height())
    frame.move(x, y)
    frame.show()


def shortcut_bar(parent, context):
    frame, grid = _popup(parent)
    for i, button in enumerate(_buttons(catalog.SHORTCUT_BAR[context], labels=False)):
        button.refresh()
        button.clicked.connect(frame.close)
        for action in button.menu().actions() if button.menu() else []:
            action.triggered.connect(frame.close)
        grid.addWidget(button, i // 5, i % 5)
    _open_at_pointer(frame)
    return frame


def view_popup(parent):
    frame, grid = _popup(parent)
    for i, (name, label, key) in enumerate(catalog.VIEWS):
        button = CommandButton((name, label))
        button.setText(tr(label))
        shown = QtGui.QKeySequence(key).toString(QtGui.QKeySequence.NativeText)
        button.setToolTip(f"{tr(label)} ({shown})")
        button.setMinimumWidth(76)
        button.refresh()
        button.clicked.connect(frame.close)
        grid.addWidget(button, i // 4, i % 4)
    _open_at_pointer(frame)
    return frame
