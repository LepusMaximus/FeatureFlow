# SPDX-License-Identifier: LGPL-2.1-or-later
"""For tests while someone works at the same Mac: see UNSEEN in run.sh."""
import ctypes
import ctypes.util
import sys

from PySide import QtCore, QtWidgets

if sys.platform == "darwin":
    _objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
    _objc.objc_getClass.restype = _objc.sel_registerName.restype = ctypes.c_void_p
    _objc.objc_getClass.argtypes = _objc.sel_registerName.argtypes = [ctypes.c_char_p]
    _get = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(
        ("objc_msgSend", _objc))
    _put = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)(
        ("objc_msgSend", _objc))
    _app = _get(_objc.objc_getClass(b"NSApplication"), _objc.sel_registerName(b"sharedApplication"))
    _put(_app, _objc.sel_registerName(b"setActivationPolicy:"), 2)  # can never be in front


class Veil(QtCore.QObject):
    def eventFilter(self, obj, event):
        if (event.type() in (QtCore.QEvent.Polish, QtCore.QEvent.Show, QtCore.QEvent.WinIdChange)
                and obj.isWidgetType() and obj.isWindow() and obj.windowOpacity() > 0):
            obj.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
            obj.setWindowOpacity(0)
        return False


_main = QtWidgets.QApplication.instance()
_main.setProperty("veil", True)
_veil = Veil(_main)
_main.installEventFilter(_veil)
for _w in _main.topLevelWidgets():
    _w.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
    _w.setWindowOpacity(0)
