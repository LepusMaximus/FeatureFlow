# SPDX-License-Identifier: LGPL-2.1-or-later
"""The panel of the print check: printer, position, and a tour through what to change."""
import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import printing, printview, simulation, workflow
from .catalog import tr
from .simpanel import AMBER, GREEN, RED, WIDTH, Card, ShortNumber, _button, _quiet, _tool

Qt = QtCore.Qt
QUICK = 5.  # seconds; a check that takes longer is not repeated by itself
FLAT = "FeatureFlow_PrintRow"


class Row(QtWidgets.QFrame):
    """One spot in the list; a click goes there."""

    def __init__(self, text, color, action, on, done):
        super().__init__()
        self._action = action
        self.setObjectName(FLAT)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(f"#{FLAT} {{ border: none; border-radius: 6px; background: "
                           + ("rgba(47, 127, 224, 90)" if on else "transparent") + "; }")
        line = QtWidgets.QHBoxLayout(self)
        line.setContentsMargins(6, 3, 6, 3)
        line.setSpacing(8)
        dot = QtWidgets.QLabel("✓" if done else "")
        dot.setFixedSize(12, 12)
        dot.setAlignment(Qt.AlignCenter)
        dot.setStyleSheet(f"color: {GREEN};" if done else
                          f"background: {color}; border-radius: 6px;")
        line.addWidget(dot)
        label = QtWidgets.QLabel(text)
        label.setWordWrap(True)
        label.setEnabled(not done)
        line.addWidget(label, 1)

    def mousePressEvent(self, _event):
        QtCore.QTimer.singleShot(0, self._action)  # the row is gone once the list is filled anew


class Panel(QtWidgets.QDockWidget):
    def __init__(self, window, controller):
        super().__init__(tr("3D Print"), window)
        self.setObjectName("FeatureFlow_Printing")
        self.setFeatures(QtWidgets.QDockWidget.NoDockWidgetFeatures)
        self.setTitleBarWidget(QtWidgets.QWidget(self))
        self._controller = controller
        self.view = printview.PrintView(window)
        self.report = self.current = self.offer = None
        self._piece, self._state, self._message = None, None, ""
        self._busy = False
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page = QtWidgets.QWidget()
        column = QtWidgets.QVBoxLayout(page)
        column.setContentsMargins(8, 6, 8, 6)
        column.setSpacing(6)
        scroll.setWidget(page)
        self.setWidget(scroll)
        self.setMinimumWidth(WIDTH)
        self._scroll = scroll
        self._build(column)
        page.installEventFilter(self)
        window.addDockWidget(Qt.RightDockWidgetArea, self)
        self.hide()

    def eventFilter(self, watched, event):
        if event.type() in (QtCore.QEvent.LayoutRequest, QtCore.QEvent.Resize):
            bar = self._scroll.verticalScrollBar()
            width = self._scroll.widget().minimumSizeHint().width()
            width += bar.sizeHint().width() if bar.maximum() > 0 else 0
            self.setMinimumWidth(max(WIDTH, width))
        return super().eventFilter(watched, event)

    # --- layout -----------------------------------------------------------------------
    def _build(self, column):
        self.printer_card = card = Card(1, tr("Printer"))
        self.material_box = QtWidgets.QComboBox()
        for key, data in printing.MATERIALS.items():
            self.material_box.addItem(tr(data[0]), key)
        self.material_box.setToolTip(tr("Material"))
        self.material_box.activated.connect(
            lambda i: self._printer(material_=self.material_box.itemData(i)))
        card.head.addWidget(self.material_box)
        row = QtWidgets.QHBoxLayout()
        self.nozzle_box = QtWidgets.QComboBox()
        for size in printing.NOZZLES:
            self.nozzle_box.addItem(tr("Nozzle {}").format(printing.mm(size)), size)
        self.nozzle_box.activated.connect(self._pick_nozzle)
        row.addWidget(self.nozzle_box, 1)
        row.addWidget(_quiet(tr("Layer height"), False))
        self.layer_field = ShortNumber()
        self.layer_field.setDecimals(2)
        self.layer_field.setRange(.04, 1)
        self.layer_field.setSuffix(" mm")
        self.layer_field.setSingleStep(.04)
        self.layer_field.setKeyboardTracking(False)
        self.layer_field.setMinimumWidth(86)
        self.layer_field.valueChanged.connect(lambda _height: self._typed())
        row.addWidget(self.layer_field)
        card.body.addLayout(row)
        card.set_done(True)
        column.addWidget(card)

        self.place_card = card = Card(2, tr("How does it lie on the bed?"))
        self.piece_box = QtWidgets.QComboBox()
        self.piece_box.activated.connect(self._pick_piece)
        card.body.addWidget(self.piece_box)
        self.place_text = QtWidgets.QLabel()
        self.place_text.setWordWrap(True)
        card.body.addWidget(self.place_text)
        self.better_button = _button(tr("Lay it like that"), self.take_better)
        card.body.addWidget(self.better_button)
        row = QtWidgets.QHBoxLayout()
        self.face_button = _tool(tr("Selected face down"), self.face_down,
                                 tr("Click a flat face of the part first: it will lie on the bed"))
        row.addWidget(self.face_button)
        row.addStretch(1)
        self.way_box = QtWidgets.QComboBox()
        for way in printing.WAYS:
            self.way_box.addItem(tr("{} up").format(way.upper()), way)
        self.way_box.addItem(tr("At an angle"), "")
        self.way_box.setToolTip(tr("The direction of the part that points upwards on the printer"))
        self.way_box.activated.connect(self._pick_way)
        row.addWidget(self.way_box)
        card.body.addLayout(row)
        column.addWidget(card)

        self.check_card = card = Card(3, tr("Check"))
        self.check_button = _button(tr("Check the Print"), self.check, primary=True)
        card.body.addWidget(self.check_button)
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        card.body.addWidget(self.summary)
        column.addWidget(card)

        self.spot_card = card = Card(4, tr("Go through it"))
        self.back_button = _tool("◀", lambda: self.step(-1), tr("Previous spot"))
        self.count = _quiet("", False)
        self.next_button = _tool("▶", lambda: self.step(1), tr("Next spot"))
        for widget in (self.back_button, self.count, self.next_button):
            card.head.addWidget(widget)
        self.what = QtWidgets.QLabel()
        self.what.setWordWrap(True)
        font = self.what.font()
        font.setPointSizeF(font.pointSizeF() * 1.12)
        font.setBold(True)
        self.what.setFont(font)
        card.body.addWidget(self.what)
        self.how = QtWidgets.QLabel()
        self.how.setWordWrap(True)
        card.body.addWidget(self.how)
        self.fix_button = _button("", self.repair, primary=True)
        card.body.addWidget(self.fix_button)
        row = QtWidgets.QHBoxLayout()
        self.fine_button = _tool(tr("Fine as it is"), self.accept,
                                 tr("Does not mention this spot again"), True)
        row.addWidget(self.fine_button)
        self.edit_button = _tool(tr("Open the feature"), self.edit,
                                 tr("Opens the feature that made this face, to change it"))
        row.addWidget(self.edit_button)
        row.addStretch(1)
        self.all_button = _tool(tr("Show all"), self.overview)
        row.addWidget(self.all_button)
        card.body.addLayout(row)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        card.body.addWidget(self.note)
        self.rows = QtWidgets.QVBoxLayout()
        self.rows.setSpacing(1)
        card.body.addLayout(self.rows)
        column.addWidget(card)

        self.save_card = card = Card(5, tr("For the slicer"))
        self.save_button = _button(tr("Save 3MF or STL"), self.save,
                                   tip=tr("Saves the part the way it lies on the bed"))
        card.body.addWidget(self.save_button)
        column.addWidget(card)
        column.addStretch()

    # --- printer and position ---------------------------------------------------------
    def _printer(self, **what):
        printing.set_printer(**what)
        self._recheck()

    def _pick_nozzle(self, index):
        size = self.nozzle_box.itemData(index)
        if size != printing.nozzle():
            self._printer(nozzle_=size, layer_=round(size / 2, 2))

    def _typed(self):
        height = round(self.layer_field.value(), 2)
        if height != round(printing.layer(), 2):
            self._printer(layer_=height)

    def piece(self):
        """The part that is checked: the one chosen, else what is selected, else the first."""
        found = printing.pieces()
        if (self._piece is None or not self._piece.alive()
                or self._piece.obj.Document != App.ActiveDocument
                or self._piece.key not in [p.key for p in found]):
            self._piece = printing.picked(found)[0] or (found[0] if found else None)
        return self._piece

    def _choose(self, piece):
        if self._piece is None or piece.key != self._piece.key:
            self._piece, self.report, self.current = piece, None, None
            self.view.hide()

    def _pick_piece(self, index):
        found = next((p for p in printing.pieces() if p.key == self.piece_box.itemData(index)),
                     None)
        if found is not None:
            self._choose(found)
            self.check()

    def _lay(self, up):
        self._message = ""
        self.piece().lay(up)
        self.current = None
        self.check()

    def _pick_way(self, index):
        way = self.way_box.itemData(index)
        if way and self.piece() is not None:
            self._lay(self.piece().placement().Rotation.multVec(printing.WAYS[way]))
        else:
            self._again()

    def face_down(self):
        piece, number = printing.picked(printing.pieces())
        if piece is None or number is None or piece.shape().Faces[
                number].Surface.TypeId != "Part::GeomPlane":
            return self._say(tr("Click a flat face of the part first: it will lie on the bed"))
        self._choose(piece)
        face = piece.shape().Faces[number]
        points, triangles = face.tessellate(.1)
        a, b, c = (points[i] for i in triangles[0])
        Gui.Selection.clearSelection()
        down = (b - a).cross(c - a)
        down.normalize()
        self._lay(down * -1)

    def take_better(self):
        if self.report is not None and self.report.better is not None:
            self._lay(printing.V(*map(float, self.report.better[0])))

    # --- checking ---------------------------------------------------------------------
    def check(self):
        """Checks the part that is selected, or the one of last time."""
        chosen, _face = printing.picked(printing.pieces())
        if chosen is not None:
            self._choose(chosen)
        piece = self.piece()
        if piece is None:
            return self._say(tr("There is no part to check yet."))
        Gui.Selection.clearSelection()
        self._run(piece)

    def _run(self, piece):
        if self._busy:
            return
        self._busy, self._message = True, ""
        QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._take(printing.Report(piece))
        except Exception as err:
            App.Console.PrintError(f"FeatureFlow: {err!r}\n")
            self.report = None
            self.view.hide()
            self._message = tr("The shape of this part could not be read. "
                               "Evaluate > Check may show what is wrong with it.")
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
            self._busy = False
        self._again()

    def _take(self, report):
        """Shows a new report, at the spot that is nearest to the last one."""
        last, self.report = self.current, report
        self.current = None
        self.view.show(report)
        if last is not None:
            same = [f for f in report.open() if f.kind == last.kind and
                    sum((f.center - last.center) ** 2) < (.1 * report.model.size) ** 2]
            if same:
                self.current = same[0]
                self.view.select(same[0], fly=False)
        self._offer()
        QtCore.QTimer.singleShot(60, lambda: self._suggest(report))

    def _suggest(self, report):
        """Once the result is shown, looks for a better way to lay the part down."""
        if report is not self.report or not self.isVisible():
            return
        QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            report.suggest()
        except Exception as err:
            App.Console.PrintLog(f"FeatureFlow: {err!r}\n")
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._again()

    def _recheck(self):
        if self.report is not None and self.report.piece.alive():
            self._run(self.report.piece)
        else:
            self._again()

    # --- the tour ---------------------------------------------------------------------
    def _offer(self):
        self.offer = None
        if self.current is not None:
            try:
                self.offer = printing.repair(self.report, self.current)
            except Exception as err:
                App.Console.PrintLog(f"FeatureFlow: {err!r}\n")

    def go(self, found):
        self.current, self._message = found, ""
        self._offer()
        self.view.select(found)
        self._again()

    def step(self, way):
        """To the next spot that is still open, round and round."""
        if self.report is None:
            return self.check()
        spots = self.report.open()
        if not spots:
            return
        if self.current in spots:
            at = (spots.index(self.current) + way) % len(spots)
        else:
            at = 0 if way > 0 else len(spots) - 1
        self.go(spots[at])

    def overview(self):
        self.current = self.offer = None
        self.view.select(None)
        Gui.runCommand("Std_ViewFitAll")
        self._again()

    def accept(self):
        found, report = self.current, self.report
        if found is None:
            return
        fine = report.piece.accepted(found) is None
        report.piece.accept(found, fine)
        if fine and report.open():
            later = report.findings[report.findings.index(found):] + report.findings
            return self.go(next(f for f in later if f in report.open()))
        self.view.select(found, fly=False)
        self._again()

    def repair(self):
        if self.offer is None or self._busy:
            return
        self._busy = True
        QtWidgets.QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            report, message = self.offer[1]()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
            self._busy = False
        if report is None:
            self.offer, self._message = None, message
            return self._again()
        done = tr("Done: {}. Ctrl+Z takes it back.").format(self.offer[0])
        self.current = None
        self._take(report)
        if report.open():
            self.go(report.open()[0])
        self._message = done
        self._again()

    def _feature(self):
        """The feature that made the face of the spot on show, or a sketch-free part itself."""
        source = printing._source(self.report.piece)
        if source.TypeId != "PartDesign::Body":
            return source if source.ViewObject else None
        placement = self.report.shape.Placement
        at = placement.inverse().multVec(printing.V(*map(float, self.current.center)))
        import Part

        spot = Part.Vertex(at)
        near = .02 + self.report.model.size / 2000
        for obj in source.Group:  # the first one that has material's surface there
            if obj.isDerivedFrom("PartDesign::Feature") and not getattr(
                    obj, "Suppressed", False) and not obj.Shape.isNull() and obj.Shape.Faces:
                if min(f.distToShape(spot)[0] for f in obj.Shape.Faces) < near:
                    return obj
        return None

    def edit(self):
        feature = self._feature() if self.current is not None else None
        if feature is None:
            return self._say(tr("The feature was not found. Look for it in the model tree."))
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(feature)
        Gui.getDocument(feature.Document.Name).setEdit(feature)

    def save(self):
        piece = self.piece()
        if piece is None:
            return self._say(tr("There is no part to check yet."))
        start = os.path.join(
            os.path.dirname(piece.obj.Document.FileName) or os.path.expanduser("~"),
            piece.obj.Label + ".3mf")
        path, _kind = QtWidgets.QFileDialog.getSaveFileName(
            Gui.getMainWindow(), tr("Save 3MF or STL"), start, "3MF (*.3mf);;STL (*.stl)")
        if path:
            printing.save(piece, path)
            self._say(tr("Saved: {}").format(os.path.basename(path)))

    def _say(self, text):
        Gui.getMainWindow().statusBar().showMessage(text, 8000)
        self._message = text
        self._again()

    # --- keeping up with the document -------------------------------------------------
    def open(self):
        self.show()
        if self.report is not None and self.report.piece.alive():
            if self.report.piece.obj.Document == App.ActiveDocument:
                self.view.show(self.report)
                self.view.select(self.current, fly=False)
        self._again()

    def close_panel(self):
        self.view.hide()
        self.hide()

    def shut_down(self):
        self.close_panel()

    def _again(self):
        self._state = None
        self.refresh()

    def _snapshot(self, piece):
        if piece is None:
            return (None, self._message)
        return ([(p.key, p.obj.Label) for p in printing.pieces()], piece.signature(),
                tuple(getattr(piece.obj, printing.FINE, ())), id(self.report), id(self.current),
                self._message, workflow.edited_sketch() is None and not Gui.Control.activeDialog())

    def refresh(self):
        if not self.isVisible() or self._busy:
            return
        if self.report is not None and (not self.report.piece.alive()
                                        or self.report.piece.obj.Document != App.ActiveDocument):
            self.report = self.current = self.offer = self._piece = None
            self.view.hide()
        piece = self.piece()
        state = self._snapshot(piece)
        if state == self._state:
            return
        self._state = state
        if (self.report is not None and state[1] != self.report.signature and state[-1]
                and self.report.seconds < QUICK):
            return self._run(piece)  # the model has changed
        self._fill(piece)

    def _fill(self, piece):
        self.material_box.setCurrentIndex(self.material_box.findData(printing.material()))
        sizes = [abs(s - printing.nozzle()) for s in printing.NOZZLES]
        self.nozzle_box.setCurrentIndex(sizes.index(min(sizes)))
        if not self.layer_field.hasFocus():
            self.layer_field.setValue(printing.layer())
        self.check_button.setEnabled(piece is not None)
        self.save_button.setEnabled(piece is not None)
        self.place_card.setVisible(piece is not None)
        report = self.report
        old = report is not None and piece is not None and (
            self._state[1] != report.signature)
        if piece is not None:
            self._fill_place(piece, report)
        self.spot_card.setVisible(report is not None and bool(report.findings))
        self.check_card.set_done(report is not None and not old)
        self.check_button.setVisible(report is None or old)
        if report is None:
            text = self._message or (tr("There is no part to check yet.") if piece is None else tr(
                "Looks for overhangs, bridges, thin walls, small holes, tight gaps and a poor "
                "stand, and leads you from spot to spot."))
        elif old:
            text = tr("The part has changed since the last check.")
        else:
            text = self._verdict(report)
        if report is not None and not report.findings and self._message:
            text += "<br>" + self._message  # there is no list below to show it in
        self.summary.setText(text)
        if report is not None:
            self._fill_spots(report)

    def _verdict(self, report):
        spots = report.open()
        bad = sum(f.bad for f in spots)
        if not spots:
            return f'<b style="color: {GREEN}">' + tr("Ready to print.") + "</b> " + tr(
                "Nothing left to change.")
        texts = []
        if bad:
            texts.append(f'<b style="color: {RED}">' + tr("{} × must be changed").format(bad)
                         + "</b>")
        if len(spots) > bad:
            texts.append(f'<b style="color: {AMBER}">' + tr("{} × better changed").format(
                len(spots) - bad) + "</b>")
        text = "<br>".join(texts)
        if report.supports > 1:
            text += "<br>" + tr("As it is, {} would need supports.").format(
                simulation.text(round(report.supports), "mm²"))
        return text

    def _fill_place(self, piece, report):
        found = printing.pieces()
        self.piece_box.clear()
        for other in found:
            self.piece_box.addItem(other.obj.Label, other.key)
        self.piece_box.setCurrentIndex(next(
            (i for i, p in enumerate(found) if p.key == piece.key), -1))
        self.piece_box.setVisible(len(found) > 1)
        own = getattr(piece.obj, printing.UP, None) or printing.V(0, 0, 1)
        way = next((k for k, v in printing.WAYS.items() if (v - own).Length < 1e-4), "")
        self.way_box.setCurrentIndex(self.way_box.findData(way))
        better = report.better if report is not None else None
        self.better_button.setVisible(better is not None)
        self.place_card.set_done(report is not None and better is None)
        if better is None:
            text = tr("The blue plate is the bed of the printer.") if report else ""
        elif better[2] > 1 and better[1] < 1:
            text = tr("There is a better way: laid down differently, it needs no supports.")
        elif better[1] < .9 * better[2]:
            text = tr("There is a better way: laid down differently, it needs {} % less "
                      "supports.").format(round(100 - 100 * better[1] / better[2]))
        else:
            text = tr("There is a better way: laid down differently, it stands more firmly.")
        self.place_text.setText(text)
        self.place_text.setVisible(bool(text))

    def _fill_spots(self, report):
        spots, found = report.open(), self.current
        self.spot_card.set_done(not spots)
        self.count.setText(f"{spots.index(found) + 1} / {len(spots)}" if found in spots
                           else str(len(spots)) if spots else "")
        for button in (self.back_button, self.next_button):
            button.setEnabled(bool(spots))
        on = found is not None
        for widget in (self.what, self.how, self.fine_button, self.all_button, self.edit_button):
            widget.setVisible(on)
        if printing._source(report.piece).TypeId == "Part::Feature":  # imported, has no features
            self.edit_button.hide()
        self.fix_button.setVisible(on and self.offer is not None)
        if on:
            self.what.setText(printing.title(found))
            self.how.setText(printing.advice(found, report.limits))
            self.fine_button.setChecked(report.piece.accepted(found) is not None)
            if self.offer is not None:
                self.fix_button.setText(self.offer[0])
        self.note.setText(self._message)
        self.note.setVisible(bool(self._message))
        while self.rows.count():
            item = self.rows.takeAt(0).widget()
            if item is not None:
                item.hide()
                item.deleteLater()
        for one in report.findings:
            self.rows.addWidget(Row(
                printing.title(one), RED if one.bad else AMBER, lambda f=one: self.go(f),
                one is found, report.piece.accepted(one) is not None))
