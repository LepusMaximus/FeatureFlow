# SPDX-License-Identifier: LGPL-2.1-or-later
"""One window for a whole indexing table: seen from above, with what happens at each stop. It puts
robots there with their steps, and a belt and a tray if they are wanted."""
import math

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui, QtWidgets

from . import cell, cellparts, cellplan, celltable, controller, robot, robotcamera, simulation
from .catalog import N, tr
from .simpanel import RED, _quiet, _tool
from .solver.line import HAND, serves, span, stop_of

Qt, V = QtCore.Qt, App.Vector
NEW = "+"  # a robot that is yet to be made
ROLES = {"load": (N("Load"), "#2f7fe0"), "unload": (N("Unload"), "#e09a1a")}  # title, color


def degrees(angle):
    """“45” or “51,43”"""
    text = simulation.fixed(angle, 2)
    return text.rstrip("0").rstrip(",.") if "," in text or "." in text else text


class Plan:
    """What a table is to be: sizes and {stop: (role, robot's name or None)}."""

    def __init__(self, sizes, roles=None):
        self.sizes, self.roles = dict(sizes), dict(roles or {})

    def many(self):
        return round(self.sizes["stops"])

    def steps(self):
        return celltable.pitches(self.sizes) or 1

    def group(self, stop):
        """The stops that do the same as this one, because the table goes on by several places."""
        return [(stop - 1 + k) % self.many() + 1 for k in range(min(abs(self.steps()), self.many()))]

    def put(self, stop, role, who=None):
        for k in self.group(stop):
            if role is None:
                self.roles.pop(k, None)
            else:
                self.roles[k] = role, who

    def propose(self, robots):
        """One robot loads and another unloads, after most of a round."""
        self.roles = {}
        room = self.many() // abs(self.steps())
        who = [*robots, NEW, NEW]
        self.spread({0: ("load", who[0]), max(3 * room // 4, 1): ("unload", who[1])})

    def spread(self, roles):
        """roles: {how many steps after the first stop: (role, robot)}"""
        wide, room = abs(self.steps()), self.many() // abs(self.steps())
        for n, role in roles.items():
            self.put((n if self.steps() > 0 else -n % room) * wide + 1, *role)

    def way(self, start):
        """The stops that a part from a start comes to, one after the other."""
        out, here = [], start
        for _n in range(self.many()):
            here = (here - 1 + self.steps()) % self.many() + 1
            out.append(here)
            if here == start:
                break
        return out

    def troubles(self):
        """What does not fit yet, in words."""
        of = {role: sorted(k for k, r in self.roles.items() if r[0] == role) for role in ROLES}
        out = []
        if not of["load"]:
            out.append(tr("Nobody puts parts on the table yet."))
        if not of["unload"]:
            out.append(tr("Nobody takes parts off the table yet."))
        for start in of["load"] if of["unload"] else ():
            way = self.way(start)
            if not any(k in of["unload"] for k in way):
                out.append(tr("Parts from stop {} never come to a stop where they are taken off.").format(
                    start))
        return out

    def told(self):
        """The whole thing in a few words."""
        wide, out = abs(self.steps()), []
        out.append(tr("One part with each step.") if wide == 1 else tr(
            "{} parts with each step: every robot works at {} stops.").format(wide, wide))
        for role, (title, _color) in ROLES.items():
            stops = sorted(k for k, r in self.roles.items() if r[0] == role)
            if stops:
                out.append(tr("{}: stop {}").format(tr(title), cell.stops_text(stops)))
        return "\n".join(out)


class Top(QtWidgets.QWidget):
    """The table from above. A click on a stop asks what is to happen there."""

    picked = QtCore.Signal(int)

    def __init__(self, plan):
        super().__init__()
        self.plan = plan
        self.setMinimumSize(520, 400)
        self.setMouseTracking(True)
        self._over = None

    def _spots(self):
        """(middle, radius, [(x, y)] of the stops, radius of a stop)"""
        side = min(self.width(), self.height())
        mid, r, many = QtCore.QPointF(self.width() / 2, self.height() / 2), .305 * side, self.plan.many()
        dot = min(.085 * side, .8 * math.pi * r / many)
        return mid, r, [mid + QtCore.QPointF(r * math.cos(a), -r * math.sin(a)) for a in (
            2 * math.pi * k / many for k in range(many))], dot

    def spot(self, stop):
        return self._spots()[2][stop - 1].toPoint()

    def _hit(self, at):
        _mid, _r, spots, dot = self._spots()
        near = min(range(len(spots)), key=lambda k: (spots[k] - at).manhattanLength())
        return near + 1 if math.hypot(spots[near].x() - at.x(), spots[near].y() - at.y()) < (
            1.6 * dot) else None

    def mouseMoveEvent(self, event):
        over = self._hit(event.position())
        self.setCursor(Qt.PointingHandCursor if over else Qt.ArrowCursor)
        if over != self._over:
            self._over = over
            self.update()

    def leaveEvent(self, _event):
        self._over = None
        self.update()

    def mousePressEvent(self, event):
        stop = self._hit(event.position())
        if stop:
            self.picked.emit(stop)

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        mid, r, spots, dot = self._spots()
        text = self.palette().color(QtGui.QPalette.WindowText)
        soft = QtGui.QColor(text)
        soft.setAlpha(40)
        painter.setPen(Qt.NoPen)
        painter.setBrush(soft)
        painter.drawEllipse(mid, r + 1.25 * dot, r + 1.25 * dot)
        over = self.plan.group(self._over) if self._over else ()
        for stop, at in enumerate(spots, 1):
            role = self.plan.roles.get(stop)
            color = QtGui.QColor(ROLES[role[0]][1]) if role else QtGui.QColor(128, 138, 150, 110)
            painter.setPen(QtGui.QPen(text if stop in over else Qt.transparent, 2))
            painter.setBrush(color)
            painter.drawEllipse(at, dot, dot)
            painter.setPen(QtGui.QColor("white"))
            font = self.font()
            font.setBold(True)
            font.setPixelSize(max(int(dot), 9))
            painter.setFont(font)
            painter.drawText(QtCore.QRectF(at.x() - dot, at.y() - dot, 2 * dot, 2 * dot),
                             Qt.AlignCenter, str(stop))
        self._labels(painter, mid, r, spots, dot, text)
        self._arrow(painter, mid, r, dot, text)

    def _labels(self, painter, mid, r, spots, dot, text):
        """What happens, once for each station, outside of its stops."""
        font = self.font()
        font.setPixelSize(13)
        painter.setFont(font)
        painter.setPen(text)
        for stop, at in enumerate(spots, 1):
            role = self.plan.roles.get(stop)
            if role is None:
                continue
            out = at - mid
            at = mid + out * ((r + 1.35 * dot + 6) / math.hypot(out.x(), out.y()))
            words = tr(ROLES[role[0]][0])
            wide = painter.fontMetrics().horizontalAdvance(words) + 4
            x = at.x() + (0 if out.x() > 8 else -wide if out.x() < -8 else -wide / 2)
            y = at.y() - 9 + 12 * out.y() / r
            x, y = min(max(x, 0), self.width() - wide), min(max(y, 0), self.height() - 19)
            painter.drawText(QtCore.QRectF(x, y, wide, 18), Qt.AlignCenter, words)

    def _arrow(self, painter, mid, r, dot, text):
        """How far the table goes with each step."""
        feed = self.plan.sizes["feed"]
        r = r - 1.9 * dot
        painter.setPen(QtGui.QPen(text, 2.5))
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(QtCore.QRectF(mid.x() - r, mid.y() - r, 2 * r, 2 * r), 0, int(feed * 16))
        a, side = math.radians(feed), math.copysign(1, feed)
        tip = mid + QtCore.QPointF(r * math.cos(a), -r * math.sin(a))
        for turn in (.45, -.45):
            b = a - side * math.pi / 2 + turn
            painter.drawLine(tip, tip + QtCore.QPointF(10 * math.cos(b), -10 * math.sin(b)))
        font = self.font()
        font.setBold(True)
        font.setPixelSize(17)
        painter.setFont(font)
        painter.drawText(QtCore.QRectF(mid.x() - r, mid.y() - r, 2 * r, 2 * r), Qt.AlignCenter,
                         degrees(abs(feed)) + "°")


class Window(QtWidgets.QDialog):
    PLAN, TOP = Plan, Top

    def __init__(self, parent, doc, owner, table=None):
        super().__init__(parent)
        self.setObjectName("FeatureFlow_TablePlan")
        self.doc, self.table, self.touched = doc, table, table is not None
        self.setWindowTitle(tr("Indexing Table"))
        names = [o.Name for o in robot.robots(doc)] if doc else []
        if owner is not None:  # the one that is chosen in the panel loads
            names.sort(key=lambda n: n != owner.Name)
        self.robots = names
        if table is not None:
            sizes, self.place = cellparts.sizes(table), App.Placement(table.Placement)
            self.plan = self.PLAN(sizes, roles_of(table))
        else:
            sizes, self.place = cellplan.fitting(owner, "table", doc) if doc else (
                cellparts.usual("table"), App.Placement())
            self.plan = self.PLAN(sizes)
            self.plan.propose(names)
        self._build()
        self._show()

    def _number(self, form, key, title, unit, digits=0):
        low, high = next(k[3:5] for k in cellparts.KINDS["table"][1] if k[0] == key)
        field = QtWidgets.QDoubleSpinBox() if digits else QtWidgets.QSpinBox()
        if digits:
            field.setDecimals(digits)
        field.setRange(low if digits else int(low), high if digits else int(high))
        field.setSuffix(unit)
        field.setValue(self.plan.sizes[key] if digits else round(self.plan.sizes[key]))
        field.valueChanged.connect(lambda v: self._set(key, float(v)))
        form.addRow(title, field)
        return field

    def _build(self):
        line = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QVBoxLayout()
        self.form = form = QtWidgets.QFormLayout()
        self.diameter = self._number(form, "diameter", tr("Diameter"), " mm")
        self.stops = self._number(form, "stops", tr("Stops"), "")
        self.feed = QtWidgets.QComboBox()
        self.feed.activated.connect(lambda _i: self._set("feed", self.feed.currentData()))
        form.addRow(tr("Feed for each step"), self.feed)
        self.back = QtWidgets.QCheckBox(tr("Turns clockwise"))
        self.back.setChecked(self.plan.sizes["feed"] < 0)
        self.back.clicked.connect(lambda _on: self._set("feed", self.feed.currentData()))
        form.addRow("", self.back)
        self.time = self._number(form, "time", tr("Time for each step"), " s", 2)
        left.addLayout(form)
        self.more = _tool("▸ " + tr("More sizes"), self._unfold)
        left.addWidget(self.more)
        self.box = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(self.box)
        form.setContentsMargins(0, 0, 0, 0)
        for key, title in (("height", tr("Height of the plate")), ("seat", tr("Height of the places")),
                           ("nest", tr("Diameter of a place"))):
            self._number(form, key, title, " mm", 1)
        self.spots = []
        for name, value in zip("XYZ", self.place.Base):
            self.spots.append(cellparts.Sizes._field(form, name, value, -1e5, 1e5))
        self.box.hide()
        left.addWidget(self.box)
        self.around = QtWidgets.QCheckBox(tr("Also a belt with parts and a tray, ready to run"))
        self.around.setToolTip(tr("For robots that are made here: parts come on a belt, the camera on "
                                  "the robot finds them, and in the end they lie on a tray"))
        self.around.setChecked(True)
        left.addWidget(self.around)
        self.said = QtWidgets.QLabel()
        self.said.setWordWrap(True)
        left.addWidget(self.said)
        self.trouble = QtWidgets.QLabel()
        self.trouble.setWordWrap(True)
        self.trouble.setStyleSheet(f"color: {RED};")
        left.addWidget(self.trouble)
        left.addStretch()
        side = QtWidgets.QWidget()
        side.setLayout(left)
        side.setFixedWidth(360)
        line.addWidget(side)
        right = QtWidgets.QVBoxLayout()
        row = QtWidgets.QHBoxLayout()
        row.addWidget(_quiet(tr("Click on a stop and choose what happens there.")), 1)
        self.proposal = _tool(tr("Propose"), self.propose, tr("Load and unload, one robot for each"))
        row.addWidget(self.proposal)
        right.addLayout(row)
        self.top = self.TOP(self.plan)
        self.top.picked.connect(self._menu)
        right.addWidget(self.top, 1)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        right.addWidget(buttons)
        line.addLayout(right, 1)

    def _unfold(self):
        self.box.setVisible(self.box.isHidden())
        self.more.setText(("▾ " if not self.box.isHidden() else "▸ ") + tr("More sizes"))

    def _set(self, key, value):
        sizes, before = self.plan.sizes, abs(self.plan.steps())
        if key == "feed":
            value = -value if self.back.isChecked() else value
        sizes[key] = value
        if key == "stops":  # as many places further as before, if that still works
            many = min(before, max(self.plan.many() // 2, 1))
            sizes["feed"] = math.copysign(360 * many / self.plan.many(), sizes["feed"])
        if key in ("stops", "feed"):
            if self.touched:
                roles = self.plan.roles = {k: r for k, r in self.plan.roles.items() if (
                    k <= self.plan.many())}
                for k, role in sorted(roles.items()):  # with a longer feed, each does more stops
                    for other in self.plan.group(k):
                        roles.setdefault(other, role)
            else:
                self.plan.propose(self.robots)
        self._show()

    def propose(self):
        self.plan.propose(self.robots)
        self.touched = False
        self._show()

    def _menu(self, stop):
        menu = QtWidgets.QMenu(self)
        for action in self.choices(stop, menu):
            menu.addAction(action)
        menu.popup(self.top.mapToGlobal(self.top.spot(stop)))
        return menu

    def who(self, role):
        """[(robot's name, text)]: who can do it"""
        title = tr(ROLES[role][0])
        return [(n, f"{title}: {self.doc.getObject(n).Label}") for n in self.robots] + [
            (NEW, f"{title}: " + tr("new SCARA"))]

    def choices(self, stop, menu):
        out = []
        for role, (_title, color) in ROLES.items():
            for name, text in self.who(role):
                dot = QtGui.QPixmap(12, 12)
                dot.fill(QtGui.QColor(color))
                action = QtGui.QAction(QtGui.QIcon(dot), text, menu)
                action.triggered.connect(lambda _=False, r=role, n=name: self.choose(stop, r, n))
                out.append(action)
        action = QtGui.QAction(tr("Nothing"), menu)
        action.triggered.connect(lambda _=False: self.choose(stop, None))
        return out + [action]

    def choose(self, stop, role, who=None):
        self.touched = True
        self.plan.put(stop, role, who)
        self._show()

    def _show(self):
        many, wide = self.plan.many(), abs(self.plan.steps())
        self.feed.blockSignals(True)
        self.feed.clear()
        for k in range(1, max(many // 2, 1) + 1):
            angle = degrees(360 * k / many)
            self.feed.addItem(tr("{}° – one place further").format(angle) if k == 1 else tr(
                "{}° – {} places further").format(angle, k), 360 * k / many)
        self.feed.setCurrentIndex(wide - 1)
        self.feed.blockSignals(False)
        self.around.setVisible(any(r[1] == NEW for r in self.plan.roles.values()))
        self.said.setText(self.plan.told())
        bad = self.plan.troubles()
        self.trouble.setText("\n".join(bad))
        self.trouble.setVisible(bool(bad))
        self.top.update()

    def placement(self):
        out, now = App.Placement(self.place), [f.value() for f in self.spots]
        out.Base = V(*(new if abs(new - old) > .06 else old for new, old in zip(now, self.place.Base)))
        return out


def roles_of(table):
    """{stop: (role, robot)} as it is now in the document."""
    out, found = {}, celltable.data(table)
    for one in robot.robots(table.Document):
        for step in cell.steps(one):
            where = stop_of(step.get("at")) if step["kind"] in ("pick", "place") else None
            if where and where[0] == table.Name:
                for k in span(step, found):
                    out[k] = "load" if step["kind"] == "place" else "unload", one.Name
    return out


# --- making it ----------------------------------------------------------------------------------------

def _runs(plan, stops):
    """The first stop of each group of stops side by side that belong to one step."""
    out, left = [], set(stops)
    for k in sorted(stops, key=lambda k: ((k - 2) % plan.many() + 1 in left, k)):
        if k in left:
            out.append(k)
            left -= set(plan.group(k))
    return out


def realize(doc, plan, place, table=None, around=True):
    """Makes or changes the table with all that belongs to it. Returns the table."""
    owners = {}

    def make():
        obj = table
        if obj is None:
            obj = cellparts.add(doc, "table", plan.sizes)
            obj.Placement = place
        else:
            celltable.change(obj, dict(plan.sizes), place)
        return obj

    obj = simulation._undoable(doc, tr("Indexing Table"), make)
    for role in ("load", "unload"):
        stops = [k for k, r in plan.roles.items() if r == (role, NEW)]
        if stops:
            first = _runs(plan, stops)[0]
            owners[role] = _robot(doc, obj, plan, plan.group(first), role)
    who = {}  # {robot: (stops where it loads, where it unloads)}
    for k, (role, name) in sorted(plan.roles.items()):
        if role in ("load", "unload"):
            one = owners[role] if name == NEW else doc.getObject(name)
            who.setdefault(one.Name, ([], []))[role == "unload"].append(k)
    for one in robot.robots(doc):
        puts, takes = who.get(one.Name, ([], []))
        made = one in owners.values() and around
        _steps(one, obj, _runs(plan, puts), _runs(plan, takes), made, plan)
    return obj


def _robot(doc, table, plan, stops, role):
    """A SCARA outside of its stops that faces them."""
    title = tr("SCARA for loading") if role == "load" else tr("SCARA for unloading")
    top = plan.sizes["height"] + plan.sizes["seat"]
    made = robot.create("scara", {"height": top + 300}, doc)
    made.Label = title
    angles = [celltable.stop_angle(plan.sizes, k) for k in stops]
    mid = math.atan2(sum(math.sin(math.radians(a)) for a in angles),
                     sum(math.cos(math.radians(a)) for a in angles))
    far = celltable.ring(plan.sizes) * math.cos(math.radians(
        360 / plan.many() * (len(stops) - 1) / 2)) + 340
    made.Placement = table.getGlobalPlacement().multiply(App.Placement(
        V(far * math.cos(mid), far * math.sin(mid), 0), App.Rotation(
            V(0, 0, 1), math.degrees(mid) + 180)))
    doc.recompute()
    return made


def _steps(one, table, puts, takes, made, plan):
    found = cell.steps(one)
    if made and not found:
        found = (_bring(one, table, puts, plan) if puts else []) + (_carry(one, table, takes, plan) if (
            takes) else [])
    else:
        have = serves(found, table.Name)
        for kind, stops, old in (("place", puts, have[0]), ("pick", takes, have[1])):
            if set(stops) == old:
                continue
            new = list(stops)
            for step in [s for s in found if s["kind"] == kind and (stop_of(s["at"]) or "")[:1] == (
                    table.Name,)]:
                if stop_of(step["at"])[1] in new:
                    new.remove(stop_of(step["at"])[1])
                elif new:
                    step["at"] = f"{table.Name}#{new.pop(0)}"
                else:
                    found.remove(step)
            for stop in new:
                cell.set_steps(one, found)
                found = found + _build(one, table, stop if kind == "place" else None,
                                              stop if kind == "pick" else None)
    if found != cell.steps(one):
        cell.set_steps(one, found)


def _build(owner, table, puts, takes):
    """Steps for a robot at a table, where it has none yet. puts, takes: first stop or None."""
    found, doc = cell.steps(owner), owner.Document
    have = serves(found, table.Name)
    new = []
    if puts and puts not in have[0]:
        if not found:
            if cellplan.standard(doc, "belt"):
                new.append(cell.suggest(owner, "belt", []))
                if cellplan.standard(doc, "camera") or robotcamera.data(owner):
                    new.append(cell.suggest(owner, "photo", new))
            new.append(cell.suggest(owner, "pick", new))
        new.append(dict(cell.suggest(owner, "place", []), at=f"{table.Name}#{puts}", nx=1, ny=1))
    if takes and takes not in have[1]:
        new.append(dict(cell.suggest(owner, "pick", []), at=f"{table.Name}#{takes}"))
        new.append(dict(cell.suggest(owner, "place", []), at="", point=cell.here_now(owner)))
    return new


def _beside(one, x, y, turn=0.):
    """A place in the numbers of a robot's foot."""
    return one.getGlobalPlacement().multiply(App.Placement(V(x, y, 0), App.Rotation(
        V(0, 0, 1), turn)))


def _aside(plan, role):
    """The side of a robot away from the other one: 1 for its left, -1 for its right."""
    def middle(wanted):
        found = [math.radians(celltable.stop_angle(plan.sizes, k)) for k, r in plan.roles.items() if (
            r[0] == wanted)]
        return found and math.atan2(sum(map(math.sin, found)), sum(map(math.cos, found)))

    own, other = middle(role), middle("unload" if role == "load" else "load")
    off = math.sin(own - other) if own != [] and other != [] else 0.
    return (1 if role == "unload" else -1) if abs(off) < 1e-6 else -1 if off > 0 else 1


def _bring(one, table, puts, plan):
    """A belt with turned parts beside a robot, and its camera."""
    side = _aside(plan, "load")
    doc, own = one.Document, cellparts.sizes(table)
    top = own["height"] + own["seat"]

    def make():
        belt = cellparts.add(doc, "belt", {"length": 900., "width": 120., "height": top - 10})
        belt.Placement = _beside(one, -300, 350 * side)
        sizes, place = cellplan.fitting(one, "light", doc, belt)
        light = cellparts.add(doc, "light", sizes)
        light.Placement = place
        thing = cellparts.add(doc, "bush")
        light.Placement = _beside(one, 25, 350 * side)
        thing.Placement = belt.Placement.multiply(App.Placement(V(200, 0, top - 10), App.Rotation()))
        return belt, light, thing

    belt, light, thing = simulation._undoable(doc, tr("Indexing Table"), make)
    cellplan.set_belt(one, belt, thing=thing, back=False, pin=False, scatter=15., turn=180., gap=110.,
                      speed=300.)
    if robotcamera.data(one) is None:
        robotcamera.add(one)
    out = [{"kind": "belt", "belt": belt.Name, "until": light.Name},
           {"kind": "photo", "camera": HAND}, {"kind": "pick", "at": HAND}]
    return [dict(cell.STEPS[s["kind"]][2], **s) for s in out + [
        {"kind": "place", "at": f"{table.Name}#{k}"} for k in puts[:1]]]


def _trays(_plan):
    """[(title, length, width, places along and across, place beside the robot, more for the step)]"""
    return [(tr("Tray"), 250., 190., 4, 3, 0., 340., {})]


def _carry(one, table, takes, plan):
    """Trays beside a robot for what it takes off the table."""
    doc, own = one.Document, cellparts.sizes(table)
    top, side = own["height"] + own["seat"], _aside(plan, "unload")
    out = [{"kind": "pick", "at": f"{table.Name}#{k}"} for k in takes[:1]]

    def make():
        for title, length, width, nx, ny, x, y, more in _trays(plan):
            obj = cellparts.add(doc, "carrier", {"length": length, "width": width, "height": 15.},
                                label=title)
            obj.Placement = place = _beside(one, x, y * side).multiply(App.Placement(
                V(0, 0, top - 25), App.Rotation()))
            at, angle = place.Base, place.Rotation.toEuler()[0]
            out.append({"kind": "place", "at": "", "nx": nx, "ny": ny, "dx": 60., "dy": 60.,
                        "point": [round(v, 2) for v in (at.x, at.y, top - 10, angle)], **more})

    simulation._undoable(doc, tr("Indexing Table"), make)
    return [dict(cell.STEPS[s["kind"]][2], **s) for s in out]


def open_(table=None):
    """Shows the window; OK makes or changes the table."""
    doc = table.Document if table is not None else App.ActiveDocument or App.newDocument()
    panel = controller.instance().robots()
    panel._leave_run()
    window = Window(Gui.getMainWindow(), doc, panel.owner(), table)
    if not window.exec():
        return None
    obj = realize(doc, window.plan, window.placement(), table, window.around.isChecked())
    Gui.Selection.clearSelection()
    panel.refresh()
    return obj
