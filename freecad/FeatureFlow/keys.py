# SPDX-License-Identifier: LGPL-2.1-or-later
"""SolidWorks default keys, active only while FeatureFlow is.

FreeCAD's shortcut table stays untouched: the filter sits on the widget that has
the focus, claims the key before Qt looks for shortcuts, and is removed again.
"""
import time

from PySide import QtCore, QtWidgets

Qt = QtCore.Qt
_TEXT = (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit,
         QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox)
_SEQUENCE_SECONDS = 2.0


class KeyFilter(QtCore.QObject):
    def __init__(self, main_window, actions):
        """actions maps (key, modifiers) to a callable."""
        super().__init__(main_window)
        self._window = main_window
        self._actions = actions
        self._widget = None
        self._prefix_time = 0.0
        self._claimed = None
        self._on = False

    def start(self):
        if not self._on:
            self._on = True
            QtWidgets.QApplication.instance().focusChanged.connect(self._focus)
            self._focus(None, QtWidgets.QApplication.focusWidget())

    def stop(self):
        if self._on:
            self._on = False
            QtWidgets.QApplication.instance().focusChanged.disconnect(self._focus)
            self._focus(None, None)

    def _focus(self, _old, new):
        if self._widget is not None:
            try:
                self._widget.removeEventFilter(self)
            except RuntimeError:  # already deleted by Qt
                pass
            self._widget = None
        if new is None or isinstance(new, _TEXT) or new.window() is not self._window:
            return
        new.installEventFilter(self)
        self._widget = new

    def eventFilter(self, _obj, event):
        kind = event.type()
        if kind not in (QtCore.QEvent.ShortcutOverride, QtCore.QEvent.KeyPress):
            return False
        mods = event.modifiers() & ~Qt.KeypadModifier
        action = self._actions.get((event.key(), mods))
        if kind == QtCore.QEvent.ShortcutOverride:
            now = time.monotonic()
            # "G, S" is one of FreeCAD's two-key shortcuts; leave its second key alone.
            in_sequence = now - self._prefix_time < _SEQUENCE_SECONDS
            if action is None or (in_sequence and mods == Qt.NoModifier):
                letter = Qt.Key_A <= event.key() <= Qt.Key_Z and mods == Qt.NoModifier
                self._prefix_time = now if letter and action is None else 0.0
                self._claimed = None
                return False
            self._claimed = (event.key(), mods)
            event.accept()
            return True
        if action is None or self._claimed != (event.key(), mods):
            return False
        event.accept()
        if not event.isAutoRepeat():
            QtCore.QTimer.singleShot(0, action)
        return True
