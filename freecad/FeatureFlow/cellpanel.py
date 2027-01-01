# SPDX-License-Identifier: LGPL-2.1-or-later
"""The card for a stacking cell in the robot panel, and what it shows in the 3D view."""
import math
import time

import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import cell, robot, robotcamera, settings, simulation
from .catalog import tr
from .simpanel import RED, Card, Timeline, _button, _quiet, _tool

Qt = QtCore.Qt
FREE, BROKEN, SIGHT = (.20, .80, .35), (.95, .22, .18), (.62, .45, .95)
PACES = (25, 50, 100, 200, 400)


class Setup(QtWidgets.QDialog):
    def __init__(self, parent, numbers):
        super().__init__(parent)
        self.setWindowTitle(tr("Set Up the Cell"))
        form, self.fields = QtWidgets.QFormLayout(self), {}
        for key, title, unit, value, low, high in cell.NUMBERS:
            whole = isinstance(value, int)
            field = QtWidgets.QSpinBox() if whole else QtWidgets.QDoubleSpinBox()
            if not whole:
                field.setDecimals(2 if high <= 30 else 1)
                field.setSuffix(unit if unit == "°" else " " + unit if unit else "")
            field.setRange(low, high)
            field.setValue(numbers.get(key, value))
            self.fields[key] = field
            form.addRow(tr(title), field)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def numbers(self):
        return {key: field.value() for key, field in self.fields.items()}


class Photos(QtWidgets.QWidget):
    """The last photo of both cameras with what was found, at the upper left of the 3D view."""

    def __init__(self, window):
        super().__init__(window)
        self.setObjectName("FeatureFlow_CellPhotos")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.shown = (None, None)
        self.hide()

    def put(self, area, photos):
        window = self.parentWidget()
        origin = area.mapTo(window, QtCore.QPoint(0, 0))
        left = origin.x()
        for panel in window.findChildren(QtWidgets.QWidget, "OverlayLeft"):
            if panel.isVisible() and panel.width() > 20:
                left = max(left, panel.mapTo(window, QtCore.QPoint(0, 0)).x() + panel.width())
        wide = int(min(max(area.width() * .24, 150), 300))
        high = round(wide * 2048 / 2448) + 20
        self.shown = photos
        self.setGeometry(left + 10, origin.y() + 10, 2 * wide + 8, high)
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHints(QtGui.QPainter.SmoothPixmapTransform | QtGui.QPainter.Antialiasing)
        wide = (self.width() - 8) / 2
        for number, photo in enumerate(self.shown):
            left = number * (wide + 8)
            painter.fillRect(QtCore.QRectF(left, 0, wide, self.height()), QtGui.QColor(40, 44, 52))
            painter.setPen(QtGui.QColor("white"))
            text = tr("Camera {}").format(number + 1)
            frame = QtCore.QRectF(left, 20, wide, self.height() - 20)
            if photo is not None:
                painter.drawImage(frame, photo["image"])
                if photo["place"] is not None:
                    x, y, angle = photo["place"]
                    text += f":  {x:.2f} / {y:.2f} / {math.degrees(angle):.2f}°"
                    painter.setPen(QtGui.QPen(QtGui.QColor("#35d07f"), 2))
                    ends = [QtCore.QPointF(frame.left() + u * frame.width(),
                                           frame.top() + v * frame.height())
                            for u, v in photo["corners"]]
                    painter.drawPolygon(QtGui.QPolygonF(ends))
                    painter.drawLine((ends[0] + ends[3]) / 2, (ends[1] + ends[2]) / 2)
                    painter.drawLine((ends[0] + ends[1]) / 2, (ends[2] + ends[3]) / 2)
            painter.setPen(QtGui.QColor("white"))
            painter.drawText(QtCore.QRectF(left + 6, 0, wide - 6, 20), Qt.AlignVCenter, text)


class Marks:
    """Light beams and lines of sight in the 3D view; cameras do not see them."""

    def __init__(self):
        self._root = self._view = None
        self._key, self._tones = None, []

    def show(self, numbers, lights, doc):
        from pivy import coin

        view = Gui.getDocument(doc.Name).ActiveView
        if not hasattr(view, "getSceneGraph"):
            return self.hide()
        key = str(sorted(numbers.items()))
        if view != self._view or key != self._key:
            self.hide()
            self._view, self._key = view, key
            self._root = root = coin.SoSeparator()
            root.ref()
            still, flat = coin.SoPickStyle(), coin.SoLightModel()
            still.style, flat.model = coin.SoPickStyle.UNPICKABLE, coin.SoLightModel.BASE_COLOR
            root.addChild(still)
            root.addChild(flat)
            s, self._tones = cell.layout(numbers), []
            for x, y, wide in ((s["light_in"], cell.Y0, s["belt"]),
                               (s["light_out"], -cell.Y0, s["carrier"][1] + 40)):
                z = cell.BELT_Z + 7
                half = wide / 2 + 24
                self._tones.append(self._lines(root, FREE, 3, [[(x, y - half, z), (x, y + half, z)]]))
            for found in cell.cameras(numbers):
                wide, high, _per_pixel = robotcamera.field(found)
                x, y, top = found["place"][:3]
                a, b, z = wide / 2, high / 2, top - found["distance"]
                corners = [(x - a, y - b, z), (x + a, y - b, z), (x + a, y + b, z),
                           (x - a, y + b, z)]
                self._lines(root, SIGHT, 1, [[(x, y, top), c] for c in corners] + [
                    corners + corners[:1]])
            view.getSceneGraph().addChild(root)
        for tone, broken in zip(self._tones, lights):
            tone.rgb.setValue(*(BROKEN if broken else FREE))

    @staticmethod
    def _lines(root, color, width, lines):
        from pivy import coin

        tone, style = coin.SoBaseColor(), coin.SoDrawStyle()
        places, drawn = coin.SoCoordinate3(), coin.SoLineSet()
        tone.rgb.setValue(*color)
        style.lineWidth = width
        points = [tuple(map(float, p)) for line in lines for p in line]
        places.point.setValues(0, len(points), points)
        drawn.numVertices.setValues(0, len(lines), [len(line) for line in lines])
        one = coin.SoSeparator()
        for node in (tone, style, places, drawn):
            one.addChild(node)
        root.addChild(one)
        return tone

    def hide(self):
        root, self._root = self._root, None
        if root is not None:
            try:
                self._view.getSceneGraph().removeChild(root)
            except Exception:  # the view is closed
                pass
            root.unref()
        self._view = self._key = None


class CellCard(QtCore.QObject):
    """Works a run out, photo by photo, then plays it."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.run, self.moment = panel, None, None
        self.marks, self.photos = Marks(), Photos(panel.parentWidget())
        self._told, self._since, self._log = "", (0., 0.), None
        self._work, self._clock = QtCore.QTimer(self), QtCore.QTimer(self)
        self._work.setInterval(1)
        self._work.timeout.connect(self._go_on)
        self._clock.setInterval(30)
        self._clock.timeout.connect(self._beat)
        self._build()

    def _build(self):
        self.card = card = Card(2, tr("Stacking Cell"))
        card.head.addWidget(_tool(tr("Set Up…"), self.set_up, tr(
            "Sizes of the parts, belts, speeds and how far parts lie off")))
        row = QtWidgets.QHBoxLayout()
        self.button = _button(tr("Run Cell"), self.play, primary=True)
        row.addWidget(self.button, 1)
        self.count = QtWidgets.QSpinBox()
        self.count.setRange(1, 200)
        self.count.setValue(8)
        self.count.setSuffix(" " + tr("parts"))
        self.count.valueChanged.connect(lambda _n: self.leave() or self.panel.refresh())
        row.addWidget(self.count)
        self.pace = QtWidgets.QComboBox()
        self.pace.setToolTip(tr("Pace of the playback"))
        for pace in PACES:
            self.pace.addItem(f"{pace} %", pace / 100)
        self.pace.setCurrentIndex(PACES.index(100))
        self.pace.activated.connect(lambda _i: self._mark())
        row.addWidget(self.pace)
        card.body.addLayout(row)
        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        card.body.addWidget(self.note)
        self.timeline = Timeline(self.show_moment)
        card.body.addWidget(self.timeline)
        self.table = QtWidgets.QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setHeaderLabels([tr("Part"), tr("Pick"), tr("Place"), tr("Offset"),
                                    tr("Cycle")])
        self.table.setToolTip(tr("Pick and place: corrections from the taught place, X and Y in mm and "
                                 "the angle. The offset in mm is that from the part below, or from the carrier, as "
                                 "camera 2 sees it"))
        self.table.itemClicked.connect(self._jump)
        card.body.addWidget(self.table)
        self.sum = _quiet()
        card.body.addWidget(self.sum)
        row = QtWidgets.QHBoxLayout()
        self.auto = QtWidgets.QCheckBox(tr("Write a log after each run"))
        self.auto.setToolTip(tr("Three tables in a folder beside the saved document: parts with "
                                "corrections, speeds over time, and events"))
        self.auto.setChecked(settings.get("CellLog"))
        self.auto.clicked.connect(lambda on: settings.put("CellLog", on))
        row.addWidget(self.auto, 1)
        self.save_button = _tool(tr("Save Log…"), self.save_log)
        row.addWidget(self.save_button)
        card.body.addLayout(row)
        card.hide()

    # --- state ----------------------------------------------------------------------------
    def playing(self):
        return self._clock.isActive() or self._work.isActive()

    def active(self):
        return self.run is not None

    def state(self):
        return (self.playing(), self.moment, self._told, id(self.run),
                len(self.run.photos) if self.run else 0)

    def set_up(self):
        owner = self.panel.owner()
        self.panel._leave_run()
        dialog = Setup(self.panel.window(), cell.data(owner)["numbers"])
        if dialog.exec():
            try:
                cell.change(owner, dialog.numbers())
            except robot.Unfit as error:
                self._told = str(error)
        self.panel.refresh()

    def play(self):
        owner = self.panel.owner()
        if self.playing():
            self.hold()
        elif self.run is None:
            self._told = ""
            if cell.in_place(owner):
                self.run = cell.Run(owner, self.count.value())
                self._work.start()
            else:
                self._told = tr("A part of the cell is missing. Undo brings it back.")
        elif self.run.record is None:
            if self.run.error is None:
                self._work.start()
            else:
                self.leave()
                return self.play()
        else:
            if self.moment is None or self.moment >= len(self.run.record["times"]) - 1:
                self.moment = 0
            self._mark()
            self._clock.start()
        self.panel.refresh()

    def _go_on(self):
        """One photo more; what the cameras see decides what comes next."""
        try:
            done = self.run.work(self.panel.view)
        except RuntimeError:
            self.run.error, done = tr("There are no camera pictures on this computer."), True
        if done:
            self._work.stop()
            if self.run.error:
                self._told = self.run.error
            else:
                self._write()
                self.moment = 0
                self._mark()
                self._clock.start()
        self.panel.refresh()

    def _write(self):
        folder = cell.log_folder(self.run.owner) if self.auto.isChecked() else None
        self._log = None
        if folder:
            try:
                self._log = cell.write_log(self.run, folder)
            except OSError:  # open in a spreadsheet, or a folder without the right to write
                self._told = tr("The log could not be written.")

    def save_log(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self.panel.window(), tr("Save Log"))
        if folder:
            try:
                self._log, self._told = cell.write_log(self.run, folder), ""
            except OSError:
                self._told = tr("The log could not be written.")
            self.panel.refresh()

    def _mark(self):
        times = self.run.record["times"] if self.run and self.run.record else None
        self._since = time.monotonic(), float(times[self.moment]) if (
            times is not None and self.moment) else 0.

    def _beat(self):
        if self.run is None or self.run.record is None or not self.panel.isVisible():
            return self._clock.stop()
        since, begun = self._since
        now = begun + (time.monotonic() - since) * self.pace.currentData()
        times = self.run.record["times"]
        self.show_moment(min(int(times.searchsorted(now)), len(times) - 1), False)
        if now >= times[-1]:
            self._clock.stop()
            self.panel.refresh()

    def _jump(self, item):
        row = self.run.cell.rows[self.table.indexOfTopLevelItem(item)]
        self.show_moment(int(self.run.record["times"].searchsorted(row["photo"])))

    def show_moment(self, moment, mark=True):
        run = self.run
        if run is None or run.record is None:
            return
        self.moment, owner = moment, run.owner
        now = float(run.record["times"][moment])
        robot.put(owner, robot.shown(owner, run.record["axes"][moment]))
        self.panel.view.stage(*run.moved(run.scene(now)))
        self.panel.view.move()
        self.marks.show(run.found, run.lights(now), owner.Document)
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if hasattr(view, "graphicsView"):
            self.photos.put(view.graphicsView(), [run.photo(c, now) for c in (0, 1)])
        self.panel._fill_jog(owner)
        self._fill_moment()
        if mark:
            self._mark()

    def hold(self):
        self._clock.stop()
        self._work.stop()

    def leave(self):
        """Ends the run: all parts are back where the document has them."""
        self.hold()
        if self.run is not None:
            owner, self.run, self.moment = self.run.owner, None, None
            self.photos.hide()
            try:
                self.panel.view.stage({}, [])
                robot.put(owner, robot.data(owner)["home"])
            except Exception:  # the document is closed
                pass

    def close(self):
        self.leave()
        self.marks.hide()
        self.photos.hide()

    # --- showing ----------------------------------------------------------------------------
    def refresh(self, owner):
        """Returns whether the robot has a cell."""
        info = cell.data(owner)
        self.card.setVisible(info is not None)
        if info is None:
            self.close()
            return False
        if self.run is not None and self.run.owner != owner:
            self.leave()
        run = self.run
        record = run.record if run else None
        if run is None:
            self.marks.show(info["numbers"], (False, False), owner.Document)
        self.button.setText(tr("Pause") if self.playing() else tr("Run Cell"))
        self.count.setEnabled(not self.playing())
        for widget in (self.timeline, self.table, self.sum):
            widget.setVisible(record is not None)
        self.save_button.setEnabled(record is not None)
        self.card.set_done(record is not None)
        self.note.setStyleSheet(f"color: {RED};" if self._told else "")
        if self._told:
            self.note.setText(self._told)
        elif run is None:
            self.note.setText(tr("Camera 1 sees how each part lies, camera 2 where the carrier and "
                                 "the part below are. The robot goes by that."))
        elif record is None:
            self.note.setText(tr("Cameras and robot at work: {} %").format(int(100 * run.share())))
        else:
            self._fill_table()
            self._fill_moment()
        return True

    def _fill_moment(self):
        record, moment = self.run.record, self.moment or 0
        now = float(record["times"][moment])
        self.timeline.fill(record["times"], record["speed"], moment, tr(
            "{} of {}, tool at {}").format(
                simulation.text(round(now, 1), "s"),
                simulation.text(round(float(record["times"][-1]), 1), "s"),
                simulation.text(round(float(record["speed"][moment])), "mm/s")))
        if not self._told:
            past = [e for e in self.run.cell.events if e[0] <= now + 1e-9][-1:]
            self.note.setText(cell.event_text(past[0]) if past else "")
        for number, row in enumerate(self.run.cell.rows):
            on = row["begin"] <= now < row["end"]
            item = self.table.topLevelItem(number)
            if item is not None and bool(item.data(0, Qt.UserRole)) != on:
                item.setData(0, Qt.UserRole, on)
                for column in range(5):
                    item.setBackground(column, QtGui.QColor(47, 127, 224, 90 if on else 0))
                if on:
                    self.table.scrollToItem(item)

    def _fill_table(self):
        if self.table.property("run") == id(self.run):
            return
        self.table.setProperty("run", id(self.run))
        self.table.clear()

        def three(found, digits):
            return "/".join(f"{x:.{digits}f}" for x in (*found[:2], math.degrees(found[2])))

        for r in self.run.cell.rows:
            self.table.addTopLevelItem(QtWidgets.QTreeWidgetItem([
                str(r["part"] + 1), three(r["grip"], 1), three(r["place"], 2),
                f'{math.hypot(*r["off"][:2]):.3f}',
                f'{r["cycle"]:.1f} s' if r["cycle"] else ""]))
        for column in range(5):
            self.table.resizeColumnToContents(column)
        lines = min(len(self.run.cell.rows), 8) + 1
        self.table.setFixedHeight(lines * max(self.table.sizeHintForRow(0), 18) + 30)
        off, turned, cycle = cell.summary(self.run)
        text = tr("Largest offset in a stack {} and {}°.").format(
            simulation.text(round(off, 3), "mm"), f"{turned:.3f}")
        if cycle:
            text += " " + tr("{} for each part.").format(simulation.text(round(cycle, 2), "s"))
        if self._log:
            text += "\n" + tr("Log: {}").format(self._log)
        self.sum.setText(text)
