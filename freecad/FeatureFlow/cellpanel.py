# SPDX-License-Identifier: LGPL-2.1-or-later
"""The card for a stacking cell in the robot panel, and what it shows in the 3D view."""
import html
import math
import os
import subprocess
import time

import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import (cell, cellbuild, cellplan, cellvision, robot, robotclash, settings,
               simulation, video)
from .catalog import tr
from .simpanel import RED, Card, Timeline, _button, _quiet, _tool

Qt = QtCore.Qt
FREE, BROKEN, SIGHT, WAY = (.20, .80, .35), (.95, .22, .18), (.62, .45, .95), (.98, .78, .20)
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
        draw_photos(painter, QtCore.QRectF(self.rect()), self.shown)


def draw_photos(painter, area, photos):
    """Both pictures side by side, with what was found in them."""
    painter.setRenderHints(QtGui.QPainter.SmoothPixmapTransform | QtGui.QPainter.Antialiasing)
    wide = (area.width() - 8) / 2
    head = area.height() - wide * 2048 / 2448
    for number, photo in enumerate(photos):
        left = area.left() + number * (wide + 8)
        painter.fillRect(QtCore.QRectF(left, area.top(), wide, area.height()),
                         QtGui.QColor(40, 44, 52))
        text = tr("Camera {}").format(number + 1)
        frame = QtCore.QRectF(left, area.top() + head, wide, area.height() - head)
        if photo is not None:
            painter.drawImage(frame, photo["image"])
            if photo["place"] is not None and photo["corners"] is not None:
                x, y, angle = photo["place"]
                text += ":  {} / {} / {}°".format(*(simulation.fixed(v, 2) for v in (
                    x, y, math.degrees(angle))))
                painter.setPen(QtGui.QPen(QtGui.QColor("#35d07f"), 2))
                ends = [QtCore.QPointF(frame.left() + u * frame.width(),
                                       frame.top() + v * frame.height())
                        for u, v in photo["corners"]]
                painter.drawPolygon(QtGui.QPolygonF(ends))
                painter.drawLine((ends[0] + ends[3]) / 2, (ends[1] + ends[2]) / 2)
                painter.drawLine((ends[0] + ends[1]) / 2, (ends[2] + ends[3]) / 2)
        painter.save()
        painter.setPen(QtGui.QColor("white"))
        font, need = painter.font(), painter.fontMetrics().horizontalAdvance(text)
        if need > wide - 12:
            font.setPointSizeF(font.pointSizeF() * (wide - 12) / need) if font.pointSizeF() > 0 else (
                font.setPixelSize(max(int(font.pixelSize() * (wide - 12) / need), 6)))
            painter.setFont(font)
        painter.drawText(QtCore.QRectF(left + 6, area.top(), wide - 6, head), Qt.AlignVCenter, text)
        painter.restore()


class Marks:
    """Light beams and lines of sight in the 3D view; cameras do not see them."""

    def __init__(self):
        self._root = self._view = None
        self._key, self._tones = None, []

    def show(self, s, lights, doc):
        """s: a layout, as far as it could be measured."""
        import numpy as np
        from pivy import coin

        view = Gui.getDocument(doc.Name).ActiveView
        if not hasattr(view, "getSceneGraph"):
            return self.hide()
        key = str([(k, str(s.get(k))) for k in (
            "belts", "spans", "wides", "light_in", "light_out", "cameras", "pick", "place")])
        if view != self._view or key != self._key:
            self.hide()
            self._view, self._key = view, key
            self._root = root = coin.SoSeparator()
            root.ref()
            still, flat = coin.SoPickStyle(), coin.SoLightModel()
            still.style, flat.model = coin.SoPickStyle.UNPICKABLE, coin.SoLightModel.BASE_COLOR
            root.addChild(still)
            root.addChild(flat)
            self._tones = []
            for n, frame in enumerate(s["belts"]):
                self._tones.append(None)
                if frame is None:
                    continue

                def at(x, y, z, frame=frame):
                    return tuple((frame @ [x, y, z, 1])[:3])

                half, side = s["spans"][n] / 2, s["wides"][n] / 2
                self._lines(root, WAY, 3, [  # the way the belt runs
                    [at(x - 30, -side * .3, 1), at(x, 0, 1), at(x - 30, side * .3, 1)]
                    for x in (-half + 60, -half + 90, half - 60, half - 30)])
                x = s.get(("light_in", "light_out")[n])
                if x is not None:
                    self._tones[n] = self._lines(root, FREE, 3, [
                        [at(x, -side - 24, 7), at(x, side + 24, 7)]])
            for found in s["cameras"]:
                if found is None:
                    continue
                (wide, high), eye = found["size"], tuple(found["eye"].Base)
                corners = [tuple(p) for p in cellplan.on_plane(found, np.array([
                    (0, 0), (wide, 0), (wide, high), (0, high)], float),
                    eye[2] - found["distance"])]
                self._lines(root, SIGHT, 1, [[eye, c] for c in corners] + [corners + corners[:1]])
            view.getSceneGraph().addChild(root)
        for tone, broken in zip(self._tones, lights):
            if tone is not None:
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
        self._film = self._clash = self._saved = None
        self.build = cellbuild.BuildCard(panel)
        self._search = QtCore.QTimer(self)
        self._search.setInterval(5)
        self._search.timeout.connect(self._look_on)
        self._work, self._clock = QtCore.QTimer(self), QtCore.QTimer(self)
        self._work.setInterval(1)
        self._work.timeout.connect(self._go_on)
        self._clock.setInterval(30)
        self._clock.timeout.connect(self._beat)
        self._build()

    def _build(self):
        self.card = card = Card(3, tr("Run"))
        card.head.addWidget(_tool(tr("Set Up…"), self.set_up, tr(
            "Parts on each carrier, speeds and how far parts lie off")))
        row = QtWidgets.QHBoxLayout()
        self.button = _button(tr("Run Cell"), self.play, primary=True)
        row.addWidget(self.button, 1)
        self.count = QtWidgets.QSpinBox()
        self.count.setRange(1, 200)
        self.count.setValue(8)
        self.count.setSuffix(" " + tr("parts"))
        self.count.valueChanged.connect(self._count)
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
        self.hit_note = QtWidgets.QLabel()
        self.hit_note.setWordWrap(True)
        self.hit_note.setStyleSheet(f"color: {RED};")
        self.hit_note.linkActivated.connect(self._show_hit)
        card.body.addWidget(self.hit_note)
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
        row = QtWidgets.QHBoxLayout()
        row.addWidget(_button(tr("Image Processing…"), self.open_vision, tip=tr(
            "See step by step how the cameras find the parts, and put the steps together yourself")))
        self.film_button = _button(tr("Save Video…"), self.save_video, tip=tr(
            "The run as a video, from where you look at the cell now"))
        row.addWidget(self.film_button)
        card.body.addLayout(row)
        card.hide()

    # --- state ----------------------------------------------------------------------------
    def _count(self, number):
        self.count.setSuffix(" " + (tr("part") if number == 1 else tr("parts")))
        self.leave()
        self.panel.refresh()

    def playing(self):
        return self._clock.isActive() or self._work.isActive()

    def active(self):
        return self.run is not None

    def state(self):
        return (self.playing(), self.moment, self._told, id(self.run),
                len(self.run.photos) if self.run else 0, self._clash is None,
                self.run.hits is None if self.run else None,
                self.build.state(self.panel.owner()) if self.run is None else None)

    def set_up(self):
        owner = self.panel.owner()
        self.panel._leave_run()
        dialog = Setup(self.panel.window(), cell.numbers(owner))
        if dialog.exec():
            cell.change(owner, dialog.numbers())
        self.panel.refresh()

    def open_vision(self):
        """At the photo in which nothing was found, or as the parts lie now."""
        self.hold()
        lost = self.run.lost if self.run else None
        return cellvision.open_window(self.panel, *(lost[:2] if lost else (0,)))

    def play(self):
        owner = self.panel.owner()
        if self.playing():
            self.hold()
        elif self.run is None:
            self._told = ""
            try:
                self.run = cell.Run(owner, self.count.value())
                self._work.start()
            except robot.Unfit as error:
                self._told = str(error)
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
                self._told = self.run.error + (" " + self.run.lost[2] if self.run.lost else "")
            else:
                self._write()
                self.moment = 0
                self._mark()
                self._clock.start()
                if settings.get("Clashes") and robotclash.available():
                    self._clash = self.run.clashes()
                    self._search.start()
        self.panel.refresh()

    def _look_on(self):
        """Looks for collisions while the run is shown, a little at a time."""
        until = time.monotonic() + .012
        try:
            while self._clash is not None and time.monotonic() < until:
                next(self._clash)
        except StopIteration:
            self._clash = None
        except Exception:  # a broken shape; not again and again
            self._clash = None
            self._search.stop()
            raise
        if self._clash is None:
            self._search.stop()
            self.panel.refresh()

    def _show_hit(self, number):
        hit = self.run.hits[int(number)]
        self._clock.stop()
        self.show_moment(int(self.run.record["times"].searchsorted(hit[0] - 1e-9)))
        self.panel.view.strike(hit[3])
        self.panel.refresh()

    # --- video -----------------------------------------------------------------------------
    def save_video(self):
        """Asks where to, then draws the run picture by picture."""
        if self._film is not None:
            return self._end_film(False)
        view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
        if self.run is None or self.run.record is None or not hasattr(view, "saveImage"):
            return None
        self.hold()
        path = self.run.owner.Document.FileName
        begin = os.path.splitext(path)[0] if path else os.path.join(
            os.path.expanduser("~"), tr("Stacking Cell"))
        path, _kind = QtWidgets.QFileDialog.getSaveFileName(
            self.panel.window(), tr("Save Video"), begin + ".mp4", tr("Video") + " (*.mp4)")
        if path:
            self.film(path)
        self.panel.refresh()
        return None

    def film(self, path, size=video.SIZES[1]):
        times, pace = self.run.record["times"], self.pace.currentData()
        try:
            writer = video.Writer(path, *size)
        except OSError:
            self._told = tr("The video could not be written.")
            return
        many = int(float(times[-1]) / pace * video.RATE) + 1
        self._told = ""
        self._film = writer, size, (k * pace / video.RATE for k in range(many)), many
        self._taken = 0
        QtCore.QTimer.singleShot(0, self._shoot)

    def _shoot(self):
        if self._film is None:
            return
        writer, size, times, many = self._film
        try:
            now = next(times, None)
            if now is None or self.run is None:
                return self._end_film(self.run is not None)
            all_ = self.run.record["times"]
            self.show_moment(min(int(all_.searchsorted(now)), len(all_) - 1))
            image = video.picture(Gui.ActiveDocument.ActiveView, *size)
            if image is None:
                raise OSError("no picture")
            painter = QtGui.QPainter(image)
            font = painter.font()
            font.setPixelSize(round(size[1] / 54))
            painter.setFont(font)
            wide = .38 * size[0]
            draw_photos(painter, QtCore.QRectF(16, 16, wide, (wide - 8) / 2 * 2048 / 2448
                                               + size[1] / 36), [
                self.run.photo(c, now) for c in (0, 1)])
            painter.end()
            writer.add(image)
        except (OSError, RuntimeError):  # no room left, or the view is closed
            self._end_film(False)
            self._told = tr("The video could not be written.")
            return self.panel.refresh()
        self._taken += 1
        self.note.setText(tr("Video: {} %").format(int(100 * self._taken / many)))
        QtCore.QTimer.singleShot(0, self._shoot)
        return None

    def _end_film(self, whole):
        film, self._film = self._film, None
        try:
            path = film[0].close(whole)
            self._saved = path if whole else None
        except (OSError, ValueError, subprocess.SubprocessError):
            self._told, self._saved = tr("The video could not be written."), None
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
        run.show(self.panel.view, now)
        self.panel.view.move()
        self.panel.view.strike([])
        self.marks.show(run.s, run.lights(now), owner.Document)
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
        if self._film is not None:
            self._end_film(False)

    def leave(self):
        """Ends the run: all parts are back where the document has them."""
        self.hold()
        self._search.stop()
        self._clash = self._saved = None
        if self.run is not None:
            run, self.run, self.moment = self.run, None, None
            owner = run.owner
            self.photos.hide()
            try:
                run.rest(self.panel.view)
                self.panel.view.strike([])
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
            self.build.hide()
            self.close()
            return False
        if self.run is not None and self.run.owner != owner:
            self.leave()
        run = self.run
        record = run.record if run else None
        if run is None:
            s = self.build.refresh(owner)
            self.marks.show(s, (False, False), owner.Document)
            self.button.setEnabled(not self.build.wrong and self.build.able is not False)
        self.film_button.setEnabled(record is not None)
        self.film_button.setText(tr("Cancel") if self._film is not None else tr("Save Video…"))
        self.button.setText(tr("Pause") if self.playing() else tr("Run Cell"))
        self.count.setEnabled(not self.playing())
        for widget in (self.timeline, self.table, self.sum):
            widget.setVisible(record is not None)
        self.save_button.setEnabled(record is not None)
        self._fill_hits(run)
        self.card.set_done(record is not None and not run.hits)
        self.note.setStyleSheet(f"color: {RED};" if self._told else "")
        if self._told:
            self.note.setText(self._told)
        elif run is None:
            self.note.setText(tr("Camera 1 sees how each part lies, camera 2 where the carrier and "
                                 "the part below are. The robot goes by that.")
                              if self.build.complete() else tr("As soon as all is in its place, the "
                                                               "cell can run."))
        elif record is None:
            self.note.setText(tr("Cameras and robot at work: {} %").format(int(100 * run.share())))
        else:
            self._fill_table()
            self._fill_moment()
        return True

    def _fill_hits(self, run):
        text = ""
        if run is not None and run.record is not None:
            if self._clash is not None:
                text = tr("Looking for collisions…")
            elif run.hits:
                text = "<br>".join(f'<a href="{n}" style="color: {RED};">' + html.escape(tr(
                    "{}: “{}” hits “{}”.").format(simulation.text(round(hit[0], 1), "s"), *hit[1:3]))
                    + "</a>" for n, hit in enumerate(run.hits[:4]))
        self.hit_note.setText(text)
        self.hit_note.setStyleSheet("" if self._clash is not None else f"color: {RED};")
        self.hit_note.setVisible(bool(text))

    def _fill_moment(self):
        record, moment = self.run.record, self.moment or 0
        now = float(record["times"][moment])
        self.timeline.fill(record["times"], record["speed"], moment, tr(
            "{} of {}, tool at {}").format(
                simulation.text(round(now, 1), "s"),
                simulation.text(round(float(record["times"][-1]), 1), "s"),
                simulation.text(round(float(record["speed"][moment])), "mm/s")))
        if not self._told and self._saved:
            self.note.setText(tr("Video: {}").format(self._saved))
        elif not self._told:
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
            return "/".join(simulation.fixed(x, digits) for x in (*found[:2], math.degrees(found[2])))

        for r in self.run.cell.rows:
            self.table.addTopLevelItem(QtWidgets.QTreeWidgetItem([
                str(r["part"] + 1), three(r["grip"], 1), three(r["place"], 2),
                simulation.fixed(math.hypot(*r["off"][:2]), 3),
                simulation.fixed(r["cycle"], 1) + " s" if r["cycle"] else ""]))
        for column in range(5):
            self.table.resizeColumnToContents(column)
        lines = min(len(self.run.cell.rows), 8) + 1
        self.table.setFixedHeight(lines * max(self.table.sizeHintForRow(0), 18) + 30)
        off, turned, cycle = cell.summary(self.run)
        text = tr("Largest offset in a stack {} and {}°.").format(
            simulation.text(round(off, 3), "mm"), simulation.fixed(turned, 3))
        if cycle:
            text += " " + tr("{} for each part.").format(simulation.text(round(cycle, 2), "s"))
        if self._log:
            text += "\n" + tr("Log: {}").format(self._log)
        self.sum.setText(text)
