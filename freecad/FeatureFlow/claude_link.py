# SPDX-License-Identifier: LGPL-2.1-or-later
"""Connection to the Claude app: off until the user switches it on, and only on this computer.

The Claude app starts resources/claude/server.py, which reaches FreeCAD through a port that
only this computer can open. Each request must carry a secret from a file that only the
user can read. Requests run in FreeCAD's own event loop, one at a time.
"""
import hmac
import json
import os
import secrets
import shutil
import sys
import zipfile

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtNetwork, QtWidgets

from . import settings
from .catalog import tr

HERE = os.path.join(os.path.dirname(__file__), "resources", "claude")
LIMIT = 2_000_000  # bytes in one request


def _folder():
    path = os.path.join(App.getUserAppDataDir(), "FeatureFlow")
    os.makedirs(path, exist_ok=True)
    return path


def connection_file():
    return os.path.join(_folder(), "claude-connection.json")


def _reply(text, failed=False):
    return {"content": [{"type": "text", "text": text}], "isError": failed}


class Link(QtCore.QObject):
    changed = QtCore.Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self._server = QtNetwork.QTcpServer(self)
        self._server.newConnection.connect(self._welcome)
        self._token = ""
        self._port = 0
        self._busy = False
        self._buffers = {}
        parent.mainWindowClosed.connect(self.stop)

    def is_on(self):
        return self._server.isListening()

    def start(self):
        if self.is_on():
            return True
        if not self._server.listen(QtNetwork.QHostAddress(QtNetwork.QHostAddress.LocalHost), 0):
            return False
        self._token = secrets.token_hex(32)
        self._port = self._server.serverPort()
        path = connection_file()
        if os.path.exists(path):
            os.remove(path)
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump({"port": self._port, "token": self._token}, file)
        self.changed.emit()
        return True

    def stop(self):
        if not self.is_on():
            return
        self._server.close()
        for connection in list(self._buffers):
            connection.abort()
        self._buffers.clear()
        self._token = ""
        try:
            with open(connection_file(), encoding="utf-8") as file:
                mine = json.load(file)["port"] == self._port
        except (OSError, ValueError, KeyError):
            mine = False
        if mine:  # a second FreeCAD may have replaced it
            os.remove(connection_file())
        self.changed.emit()

    # --- requests ----------------------------------------------------------
    def _welcome(self):
        while self._server.hasPendingConnections():
            connection = self._server.nextPendingConnection()
            self._buffers[connection] = b""
            connection.readyRead.connect(lambda c=connection: self._read(c))
            connection.disconnected.connect(lambda c=connection: self._leave(c))

    def _leave(self, connection):
        self._buffers.pop(connection, None)
        connection.deleteLater()

    def _read(self, connection):
        if connection not in self._buffers:
            return
        self._buffers[connection] += bytes(connection.readAll())
        data = self._buffers[connection]
        if len(data) > LIMIT:
            connection.abort()
        elif data.endswith(b"\n"):
            self._buffers[connection] = b""
            result = self._answer(data)
            if result is None:
                connection.abort()
            elif connection in self._buffers:
                connection.write(json.dumps(result).encode() + b"\n")
                connection.disconnectFromHost()

    def _answer(self, data):
        try:
            request = json.loads(data)
            token, tool, arguments = (request[k] for k in ("token", "tool", "arguments"))
            if not hmac.compare_digest(str(token).encode(), self._token.encode()):
                return None
        except (ValueError, KeyError, TypeError):
            return None
        if self._busy:
            return _reply("FreeCAD is still working on the previous request.", True)
        if QtWidgets.QApplication.activeModalWidget():
            return _reply("A dialog is open in FreeCAD. Ask the user to close it first.", True)
        from . import claude_tools, controller

        self._busy = True
        try:
            result = claude_tools.run(tool, arguments)
        finally:
            self._busy = False
        if tool not in claude_tools.LOOKING:
            controller.instance().layout.show_model()
        Gui.getMainWindow().statusBar().showMessage(f"Claude: {tool}", 4000)
        return result


# --- the Claude app ----------------------------------------------------------
def python():
    """A Python that the Claude app can start."""
    name = "python.exe" if sys.platform == "win32" else "python"
    if (os.environ.get("APPIMAGE") or os.environ.get("SNAP")
            or os.path.exists("/.flatpak-info")):
        return "python3"  # the system's own: other apps cannot start the one inside the package
    for folder in (os.path.join(App.getHomePath(), "bin"), os.path.dirname(sys.executable)):
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return os.path.realpath(path) if sys.platform == "win32" else path
    return shutil.which("python3") or shutil.which("python") or "python3"


def _contents():
    """The files of the extension for the Claude app."""
    with open(os.path.join(HERE, "tools.json"), encoding="utf-8") as file:
        about = json.load(file)
    manifest = {
        "manifest_version": "0.3",
        "name": "featureflow-freecad",
        "display_name": "FeatureFlow for FreeCAD",
        "version": about["version"],
        "description": "Build and change parts and assemblies in your open FreeCAD.",
        "author": {"name": "FeatureFlow"},
        "homepage": "https://github.com/LepusMaximus/FeatureFlow",
        "license": "LGPL-2.1-or-later",
        "server": {
            "type": "python",
            "entry_point": "server.py",
            "mcp_config": {
                "command": python(),
                "args": ["-I", "${__dirname}/server.py", connection_file()],
            },
        },
        "tools": [{"name": t["name"], "description": t["title"]} for t in about["tools"]],
        "compatibility": {"platforms": [sys.platform]},
    }
    files = {"manifest.json": json.dumps(manifest, indent=2).encode()}
    for name in ("server.py", "tools.json"):
        with open(os.path.join(HERE, name), "rb") as file:
            files[name] = file.read()
    return files


def bundle_file():
    return os.path.join(_folder(), "FeatureFlow.mcpb")


def is_installed():
    """The extension was handed to the Claude app, and nothing has changed since."""
    try:
        with zipfile.ZipFile(bundle_file()) as bundle:
            same = {n: bundle.read(n) for n in bundle.namelist()} == _contents()
    except (OSError, zipfile.BadZipFile):
        return False
    return same and settings.get("ClaudeReady")


def install():
    path = bundle_file()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
        for name, data in _contents().items():
            bundle.writestr(name, data)
    if QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path)):
        settings.put("ClaudeReady", True)
    else:
        QtWidgets.QMessageBox.information(
            Gui.getMainWindow(), "Claude",
            tr("No app opened the extension. Install the Claude app from claude.com/download, "
               "then open this file with it:") + "\n\n" + path)


def open_app():
    if not QtGui.QDesktopServices.openUrl(QtCore.QUrl("claude://claude.ai/new")):
        QtWidgets.QMessageBox.information(
            Gui.getMainWindow(), "Claude",
            tr("The Claude app was not found. You can get it from claude.com/download."))


def welcome():
    """Explain the connection the first time. True if the user agrees."""
    box = QtWidgets.QMessageBox(Gui.getMainWindow())
    box.setWindowTitle(tr("Connect Claude"))
    box.setText(tr("Let the Claude app see and change your open FreeCAD models?"))
    box.setInformativeText(
        tr("What Claude looks at, such as object names, sizes and pictures of the model, goes to "
           "Anthropic as part of your chat. Each change can be undone in FreeCAD. The "
           "connection ends when you switch it off, leave FeatureFlow or close FreeCAD.\n\nThe Claude app opens "
           "next and asks to install the FeatureFlow extension. This is needed once."))
    agree = box.addButton(tr("Connect and install"), QtWidgets.QMessageBox.AcceptRole)
    box.addButton(QtWidgets.QMessageBox.Cancel)
    box.exec()
    return box.clickedButton() is agree


def connect(link):
    """What the button does while the connection is off."""
    if not settings.get("ClaudeReady") and not welcome():
        return
    if not link.start():
        QtWidgets.QMessageBox.warning(Gui.getMainWindow(), "Claude",
                                      tr("The connection could not be opened."))
    elif is_installed():
        open_app()
    else:
        install()


def confirm_python():
    answer = QtWidgets.QMessageBox.warning(
        Gui.getMainWindow(), tr("Allow Python code"),
        tr("With Python, Claude can use all of FreeCAD, but also reach your files and the "
           "internet like any program you start. Read the code in the Claude app before you "
           "approve it. Allow it until FreeCAD closes?"),
        QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.Cancel, QtWidgets.QMessageBox.Cancel)
    return answer == QtWidgets.QMessageBox.Yes
