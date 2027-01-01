# SPDX-License-Identifier: LGPL-2.1-or-later
"""Starts every tool of every tab in a document and reports everything that goes wrong.

AUDIT_DOC=<file, or "none", "empty", "part"> SCRIPT=audit.py LIMIT=3000 tests/run.sh <output>
AUDIT_FROM=<number> goes on after a crash. AUDIT_ONLY=<text> takes only matching commands.
AUDIT_PRESS=<number> instead presses that many buttons of the panels, in an order that AUDIT_SEED
decides, with faces selected now and then, all in the same document.
Each line of result.txt: number, tab, command, selection, what happened.
"""
import os
import shutil
import sys
import tempfile
import time
import traceback

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtWidgets

OUT = os.environ["FEATUREFLOW_TEST_OUT"]
DOC = os.environ.get("AUDIT_DOC", "part")
START = int(os.environ.get("AUDIT_FROM", "0"))
ONLY = os.environ.get("AUDIT_ONLY", "")
KINDS = os.environ.get("AUDIT_KINDS", "nothing face edge").split()
LOG = open(os.path.join(OUT, "result.txt"), "a")
TEMP = tempfile.mkdtemp()
App.ParamGet("User parameter:BaseApp/Preferences/Dialog").SetBool("DontUseNativeFileDialog", True)
App.ParamGet("User parameter:BaseApp/Preferences/Document").SetBool("CheckExtension", False)

errors, dialogs = [], []


class Tee:
    """Errors that Python prints from slots and timers; nothing else would notice them."""

    def __init__(self, old):
        self.old = old

    def write(self, text):
        errors.append(text)
        self.old.write(text)

    def flush(self):
        self.old.flush()


sys.stderr = Tee(sys.stderr)


def report_text():
    view = Gui.getMainWindow().findChild(QtWidgets.QTextEdit, "Report view")
    return view.toPlainText() if view else ""


def log(*parts):
    print(*parts, sep=" | ", file=LOG, flush=True)


busy = [0.0]


def watchdog():
    """Closes windows that wait for an answer, and notes what they say."""
    box = QtWidgets.QApplication.activeModalWidget() or QtWidgets.QApplication.activePopupWidget()
    if box is None:
        busy[0] = 0.0
        return
    if not busy[0]:
        busy[0] = time.time()
        return
    if time.time() - busy[0] < 0.3:
        return
    busy[0] = 0.0
    text = box.windowTitle()
    if isinstance(box, QtWidgets.QMessageBox):
        text += ": " + box.text()
    dialogs.append(f"{type(box).__name__} {text}"[:200].replace("\n", " "))
    if isinstance(box, QtWidgets.QDialog):
        box.reject()
    else:
        box.close()


guard = QtCore.QTimer()
guard.timeout.connect(watchdog)
guard.start(100)


def spin(ms):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def controller():
    from freecad.FeatureFlow import controller as module
    return module.instance()


def open_doc():
    if DOC == "none":
        return None
    if DOC == "empty":
        return App.newDocument("Empty")
    if DOC == "part":
        doc = App.newDocument("Part")
        body = doc.addObject("PartDesign::Body", "Body")
        box = body.newObject("PartDesign::AdditiveBox", "Box")
        box.Length, box.Width, box.Height = 40, 30, 10
        doc.recompute()
        return doc
    path = os.path.join(TEMP, os.path.basename(DOC))
    shutil.copy(DOC, path)
    return App.openDocument(path)


def leave():
    for _ in range(3):
        if not Gui.Control.activeDialog():
            break
        for box in Gui.getMainWindow().findChildren(QtWidgets.QDialogButtonBox):
            button = (box.button(QtWidgets.QDialogButtonBox.Cancel)
                      or box.button(QtWidgets.QDialogButtonBox.Close))
            if button and button.isVisible():
                button.click()
                break
        else:
            Gui.Control.closeDialog()
        spin(50)
    if Gui.ActiveDocument and Gui.ActiveDocument.getInEdit():
        Gui.ActiveDocument.resetEdit()


def close():
    leave()
    for name in list(App.listDocuments()):
        App.closeDocument(name)
    spin(20)


def click(obj, sub):
    """Selects as a click in the 3D view does: by way of what the object is in."""
    path = sub
    while obj.getParentGeoFeatureGroup() is not None:
        path = f"{obj.Name}.{path}"
        obj = obj.getParentGeoFeatureGroup()
    Gui.Selection.addSelection(obj.Document.Name, obj.Name, path)


def pick(kind):
    Gui.Selection.clearSelection()
    if kind == "nothing" or App.ActiveDocument is None:
        return True
    for obj in App.ActiveDocument.Objects:
        shape = getattr(obj, "Shape", None)
        if (obj.ViewObject and obj.ViewObject.Visibility and hasattr(shape, "Faces")
                and shape.Faces and obj.isDerivedFrom("Part::Feature")):
            sub = {"face": "Face1", "edge": "Edge1", "object": ""}[kind]
            click(obj, sub)
            return True
    return False


def state():
    """What a tool can change; a tool after which all this is the same did nothing."""
    doc = App.ActiveDocument
    found = [len(App.listDocuments()), str(Gui.activeWorkbench().name()),
             bool(Gui.Control.activeDialog()), Gui.getMainWindow().statusBar().currentMessage(),
             controller().ribbon.current()]
    if doc:
        found += [[(o.Name, o.Visibility) for o in doc.Objects], doc.UndoCount,
                  len(doc.RedoNames), bool(Gui.ActiveDocument and Gui.ActiveDocument.getInEdit())]
    found.append(sorted(type(w).__name__ + w.objectName() for w in QtWidgets.QApplication.topLevelWidgets()
                        if w.isVisible()))
    found.append([w.text() for w in QtWidgets.QApplication.allWidgets()
                  if isinstance(w, QtWidgets.QLabel) and w.isVisible()])
    return found


def jobs():
    from freecad.FeatureFlow import catalog
    for key, _title, groups in catalog.TABS:
        yield key, None, "nothing"
        for group in groups:
            for item in group:
                for name in [i[0] for i in item[2]] if len(item) > 2 else [item[0]]:
                    for kind in KINDS:
                        yield key, name, kind


def settle(seconds=0.5):
    spin(60)
    controller()._tick()
    until = time.time() + 20
    while time.time() < until:  # a calculation that was started
        panel = controller()._panel
        if panel is None or not panel.runner.running():
            break
        spin(100)
    spin(int(seconds * 1000))


def one(number, tab, name, kind):
    del errors[:], dialogs[:]
    report = len(report_text())
    fresh = open_doc()
    spin(60)
    controller().ribbon.show_tab(tab)
    settle(0.05)
    opening = bool(errors)
    if name is None:
        settle()
    else:
        if fresh is not None and not pick(kind):
            return
        spin(20)
        command = Gui.Command.get(name)
        if command is None:
            log(number, tab, name, kind, "MISSING COMMAND")
            return
        if not command.isActive():
            if kind == "nothing":
                log(number, tab, name, kind, "off")
            return
        log(number, tab, name, kind, "start")
        before = state()
        command.run()
        spin(60)
        controller()._tick()
        silent = state() == before and not dialogs
        settle(0.25)
        if silent and state() == before and not dialogs:
            log(number, tab, name, kind, "NO EFFECT")
    leave()
    spin(60)
    bad = trouble(report)
    if errors or bad or dialogs:
        log(number, tab, name, kind, "ERROR" if errors or bad else "dialog", "; ".join(dialogs),
            ("(already on opening) " if opening else "")
            + bad.replace("\n", " ⏎ "))


def trouble(report):
    bad = [l for l in report_text()[report:].splitlines()
           if "Traceback" in l or "rror:" in l or "xception" in l]
    return "".join(errors)[-1500:] or " / ".join(bad)[:600]


def press_all(number):
    """Uses the panels as someone does who tries everything."""
    import random
    dice = random.Random(int(os.environ.get("AUDIT_SEED", "1")))
    tabs = os.environ.get("AUDIT_TABS", "simulation robot print").split()
    open_doc()
    spin(300)
    used = {}
    tab = None
    for turn in range(number):
        del errors[:], dialogs[:]
        report = len(report_text())
        if dice.random() < .05:  # closing in the middle of anything has to be all right, too
            log(turn, tab, "document closed and opened again")
            for name in list(App.listDocuments()):
                App.closeDocument(name)
            settle(.1)
            open_doc()
            settle(.1)
            if errors or trouble(report):
                log(turn, tab, "closing", "ERROR", trouble(report).replace("\n", " ⏎ "))
            del errors[:]
            report = len(report_text())
        if tab is None or dice.random() < .06:
            tab = dice.choice(tabs)
            leave()
            controller().ribbon.show_tab(tab)
            settle(.1)
        if dice.random() < .3:
            solids = [o for o in App.ActiveDocument.Objects
                      if o.ViewObject and o.ViewObject.Visibility
                      and o.isDerivedFrom("Part::Feature")
                      and getattr(getattr(o, "Shape", None), "Faces", None)]
            if solids:
                obj = dice.choice(solids)
                Gui.Selection.clearSelection()
                click(obj, f"Face{dice.randint(1, len(obj.Shape.Faces))}")
                spin(30)
        panel = {"simulation": controller()._panel, "robot": controller()._robots,
                 "print": controller()._printing}.get(tab)
        where = [panel, controller().ribbon]
        if controller().relation_bar.isVisible():
            where.append(controller().relation_bar)
        found = []
        for root in where:
            for kind in (QtWidgets.QAbstractButton, QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox,
                         QtWidgets.QSlider):
                for w in root.findChildren(kind) if root is not None else []:
                    if w.isVisible() and w.isEnabled() and not (
                            root is controller().ribbon and (
                                w.y() < 0 or not getattr(w, "item", None))):
                        name = w.text() if hasattr(w, "text") else w.objectName()
                        found.append((used.get((tab, type(w).__name__, name), 0), dice.random(),
                                      name, w))
        if not found:
            tab = None
            continue
        found.sort(key=lambda f: f[:2])
        _n, _r, name, w = found[0]
        key = (tab, type(w).__name__, name)
        used[key] = used.get(key, 0) + 1
        what = f"{type(w).__name__} {name!r} {w.toolTip()[:60]!r}".replace("\n", " ")
        log(turn, tab, what, "start")
        if isinstance(w, QtWidgets.QComboBox):
            index = dice.randrange(max(w.count(), 1))
            w.setCurrentIndex(index)
            w.activated.emit(index)
        elif isinstance(w, QtWidgets.QSlider):
            w.setValue(dice.randint(w.minimum(), w.maximum()))
        elif isinstance(w, QtWidgets.QAbstractSpinBox):
            if hasattr(w, "setValue"):
                try:
                    w.setValue(min(w.maximum(), max(w.minimum(), dice.uniform(0, 30))))
                except TypeError:
                    w.setValue(min(w.maximum(), max(w.minimum(), dice.randint(0, 30))))
                w.editingFinished.emit()
        else:
            w.click()
        settle(.25)
        if errors or dialogs or trouble(report):
            log(turn, tab, what, "ERROR" if trouble(report) else "dialog", "; ".join(dialogs),
                trouble(report).replace("\n", " ⏎ "))
        message = getattr(panel, "_message", "")
        if message:
            log(turn, tab, what, "says", str(message).replace("\n", " "))
        if Gui.Control.activeDialog() or (Gui.ActiveDocument and Gui.ActiveDocument.getInEdit()):
            leave()


def memory():
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 ** (2 if sys.platform == "darwin" else 1))


def main():
    if os.environ.get("AUDIT_LANGUAGE"):
        Gui.setLocale(os.environ["AUDIT_LANGUAGE"])
    Gui.getMainWindow().resize(1500, 950)
    Gui.activateWorkbench("FeatureFlowWorkbench")
    spin(600)
    controller().window.isActiveWindow = lambda: True  # the clock rests in the background
    if os.environ.get("AUDIT_PRESS"):
        try:
            press_all(int(os.environ["AUDIT_PRESS"]))
        except Exception:
            log("press", "ERROR", "", traceback.format_exc().replace("\n", " ⏎ "))
        log("DONE")
        os._exit(0)
    for number, job in enumerate(jobs()):
        if number < START or (ONLY and ONLY not in str(job)):
            continue
        LOG.flush()
        open(os.path.join(OUT, "at.txt"), "w").write(f"{number} {job}")
        try:
            one(number, *job)
        except Exception:
            log(number, *job, "ERROR", "", traceback.format_exc().replace("\n", " ⏎ "))
        try:
            close()
        except Exception:
            log(number, *job, "ERROR on closing", "", traceback.format_exc().replace("\n", " ⏎ "))
        if memory() > 2500:
            log(f"{number} full")  # the next process goes on
            os._exit(0)
    log("DONE")
    LOG.close()
    os._exit(0)


if os.environ.get("SCRIPT", "audit.py") == "audit.py":
    QtCore.QTimer.singleShot(2500, main)
