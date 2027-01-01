# SPDX-License-Identifier: LGPL-2.1-or-later
"""A robot cell that stacks parts on carriers, with belts, light barriers and fixed cameras.

Kept in the document, at the robot, are the numbers of the cell, which part is what, and the steps
of the image processing. Everything else is measured on the parts as they stand (cellplan). A run
is worked out anew each time. The cameras look at pictures of the 3D view: the robot only knows
where a part lies from what is found in them.
"""
import csv
import math
import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore

from . import cellparts, cellplan, cellvision, robot, robotcamera, robotclash, simulation
from .catalog import N, tr
from .cellcopies import Copies
from .cellplan import CELL, data
from .solver import clash, stacking

V = App.Vector
# name, title, unit, usual, lowest, highest
NUMBERS = [
    ("stack", N("Parts on each carrier"), "", 2, 1, 20),
    ("speed_in", N("Speed of belt 1"), "mm/s", 400., 20., 1000.),
    ("speed_out", N("Speed of belt 2"), "mm/s", 500., 20., 1000.),
    ("scatter", N("Parts lie off the middle by up to"), "mm", 20., 0., 200.),
    ("turn", N("Parts lie turned by up to"), "°", 180., 0., 180.),
    ("play", N("Carriers stand off by up to"), "mm", .3, 0., 5.),
    ("play_turn", N("Carriers stand turned by up to"), "°", .1, 0., 3.),
    ("ptp", N("Robot: speed between the belts"), "%", 100., 5., 100.),
    ("lin", N("Robot: speed up and down"), "mm/s", 250., 10., 1000.),
    ("slip", N("Parts slip in the gripper by up to"), "mm", 0., 0., 2.),
    ("repeat", N("Robot: repeats a place to within"), "mm", .02, 0., 1.),
    ("noise", N("Cameras: noise"), "", 1.5, 0., 10.),
    ("seed", N("Start number for chance"), "", 1, 1, 9999),
]
X0, Y0, BELT_Z = 350., 330., 60.  # the ready cell: where the robot picks and, mirrored, places
TABLE = (.74, .76, .79)
TEXTS = {
    "belt1_on": N("Belt 1 runs"), "belt1_off": N("Belt 1 stands"),
    "light1": N("Light barrier 1: part {}"), "photo1": N("Camera 1: photo of part {}"),
    "belt2_on": N("Belt 2 runs"), "belt2_off": N("Belt 2 stands"),
    "light2": N("Light barrier 2: carrier {}"), "pinned": N("Carrier {} is in its place"),
    "photo2": N("Camera 2: photo"), "grip": N("Part {} taken"), "release": N("Part {} put down"),
}


def usual():
    return {key: value for key, _title, _unit, value, _low, _high in NUMBERS}


def numbers(owner):
    """The numbers of the cell. Sizes that older files keep there are measured now."""
    known = usual()
    return dict(known, **{k: v for k, v in data(owner)["numbers"].items() if k in known})


# --- the cell in the document --------------------------------------------------------------------

def begin(owner):
    """Makes a robot the robot of a cell that is still to be built."""
    def make():
        group = owner.Document.addObject("App::DocumentObjectGroup", "Cell")
        group.Label = tr("Stacking Cell")
        cellplan.store(owner, {"numbers": {}, "roles": {}, "group": group.Name})

    robot.undoable(owner, tr("Build a Cell"), make)
    return owner


def end(owner):
    """The robot is without a cell again. All parts stay."""
    robot.undoable(owner, tr("Stacking Cell"), lambda: setattr(owner, CELL, ""))


def _add(owner, group, label, bodies):
    obj = owner.Document.addObject("Part::Feature", "CellPart")
    obj.Label = label
    group.addObject(obj)
    robot._dress(obj, bodies)
    obj.ViewObject.DisplayMode = "Shaded"
    return obj


def create(doc=None):
    """A ready cell in a document of its own, unless one without parts is open."""
    doc = doc or App.ActiveDocument
    if doc is None or doc.Objects:
        doc = App.newDocument(tr("Stacking Cell"))
    owner = robot.create("scara", {"arm1": 350., "arm2": 300., "stroke": 200., "height": 330.,
                                   "cups": 150.}, doc)
    simulation._undoable(doc, tr("Stacking Cell"), lambda: _build(owner))
    return owner


def _build(owner):
    """The same standard parts that anyone can put together."""
    doc, found = owner.Document, usual()
    group = doc.addObject("App::DocumentObjectGroup", "Cell")
    group.Label = tr("Stacking Cell")
    part, tray = (230., 110., 10.), (290., 170., 15.)
    size = math.hypot(*part[:2])
    wide_in, wide_out = size + 2 * found["scatter"] + 20, tray[1] + 40
    ends = (X0 - 2.9 * (size + 190) + 80, X0 + size / 2 + 90,
            X0 - 2.45 * (tray[0] + 160), X0 + 2.45 * (tray[0] + 160))
    low, high = min(ends) - 60, max(ends) + 60
    base = _add(owner, group, tr("Base"), [
        (cellparts.box((low + high) / 2, 0, -20, high - low, 1330, 20), TABLE)])
    cellplan.store(owner, {"numbers": found, "roles": {}, "group": group.Name, "base": [base.Name]})
    made = {}

    def add(key, kind, label, sizes, x, y, z=0., turn=0.):
        obj = made[key] = cellparts.add(doc, kind, sizes, (x, y, z), label, turn)
        group.addObject(obj)

    for key, y, begins, ends_, wide, label in (
            ("belt_in", Y0, ends[0], ends[1], wide_in, tr("Belt 1, parts")),
            ("belt_out", -Y0, ends[2], ends[3], wide_out, tr("Belt 2, carriers"))):
        add(key, "belt", label, {"length": ends_ - begins, "width": wide, "height": BELT_Z},
            (begins + ends_) / 2, y)
    for y, begins, long, wide in ((Y0, ends[0], size + 50, wide_in),
                                  (-Y0, ends[2], tray[0] + 40, wide_out),
                                  (-Y0, ends[3] - tray[0] - 40, tray[0] + 40, wide_out)):
        add(None, "cover", tr("Cover"), {"length": long, "width": wide, "height": BELT_Z + 75.},
            begins + long / 2, y)
    names = ("length", "width", "height")
    add("part", "part", tr("Workpiece"), dict(zip(names, part)), X0, Y0, BELT_Z)
    add("carrier", "carrier", tr("Carrier"), dict(zip(names, tray)), X0, -Y0, BELT_Z)
    del made[None]
    info = data(owner)
    cellplan.store(owner, dict(info, roles={k: o.Name for k, o in made.items()}))
    s, _wrong, _found = cellplan.measure(owner, found)
    for number, (key, label, y, wide) in enumerate((
            ("light_in", tr("Light Barrier 1"), Y0, wide_in),
            ("light_out", tr("Light Barrier 2"), -Y0, wide_out))):
        add(key, "light", label, {"width": wide, "height": BELT_Z}, X0 + cellplan.rest(s, number), y)
    angle = math.degrees(2 * math.atan((size + 2 * found["scatter"] + 40) * (
        cellplan.PIXELS[0] / cellplan.PIXELS[1]) / 2 / 780))
    for key, label, y, turn in (("camera_in", tr("Camera 1"), Y0, 0.),
                                ("camera_out", tr("Camera 2"), -Y0, 180.)):
        add(key, "camera", label, {"width": 590., "height": 850., "angle": angle}, X0, y, 0., turn)
    cellplan.store(owner, dict(info, roles={k: o.Name for k, o in made.items()}))
    s, _wrong, _found = cellplan.measure(owner, found)
    home = robot.shown(owner, cellplan.ready(owner, s)["seeds"][2])
    robot._store(owner, dict(robot.data(owner), home=home))
    robot.put(owner, home)


def view_all():
    """From the front of the robot, where neither camera's mast hides it."""
    view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
    if hasattr(view, "setCameraOrientation"):
        back = V(1., -.38, .85).normalize()
        right = V(0, 0, 1).cross(back)
        view.setCameraOrientation(App.Rotation(right, back.cross(right), back, "ZXY"))
        Gui.SendMsgToActiveView("ViewFit")


def change(owner, new):
    """New numbers for the sequence."""
    info = data(owner)
    robot.undoable(owner, tr("Stacking Cell"), lambda: cellplan.store(owner, dict(
        info, numbers=dict(numbers(owner), **new))))


def steps(owner, camera):
    """The image processing of a camera."""
    kept = (data(owner) or {}).get("vision") or [None, None]
    return kept[camera] or cellvision.usual()


def set_steps(owner, camera, found):
    info = data(owner)
    kept = list(info.get("vision") or [None, None])
    kept[camera] = found
    robot.undoable(owner, tr("Image Processing"), lambda: cellplan.store(
        owner, dict(info, vision=kept)))


def parts_of(found):
    """What a run hides in the document, because it shows copies of it."""
    return [found["part"], found["carrier"]]


def old_parts(owner):
    """Cells from version 0.23 keep all parts and carriers in the document."""
    info = data(owner)
    return [o for n in (*info.get("parts", ()), *info.get("carriers", ()))
            for o in [owner.Document.getObject(n)] if o is not None]


def copies(found, s):
    return Copies({key: (found[key], s[key + "_frame"]) for key in ("part", "carrier")})


# --- a run -------------------------------------------------------------------------------------------

class Run:
    """Some parts, one after the other. work() goes on with it, photo by photo."""

    def __init__(self, owner, count):
        import numpy as np

        self.owner, self.numbers, self.count = owner, numbers(owner), count
        s, wrong, found = cellplan.measure(owner, self.numbers)
        if wrong:
            raise robot.Unfit(next(iter(wrong.values())))
        self.s = s = cellplan.ready(owner, s)
        self.cameras, self.found = s["cameras"], found
        self.back = [np.linalg.inv(f) for f in s["belts"]]
        self.sight = cellplan.Sight(owner, s)
        self.hidden = list({*parts_of(found), *old_parts(owner)})
        self.copies = copies(found, s)
        self.steps = [steps(owner, c) for c in (0, 1)]
        self.cell = stacking.Cell(
            robot.chain(owner), robot._matrix(owner.getGlobalPlacement()), robot.inner(
                owner, robot.data(owner)["home"]), s["seeds"], s, count, self.sight.clear)
        self.photos = []  # [{camera, time, image (small), corners (0 to 1), number, place}]
        self.record = self.error = None
        self._random = np.random.default_rng(self.numbers["seed"])
        self._work, self._seen = self.cell.run(), None

    def share(self):
        return min(len(self.photos) / (2 * self.count + self.cell.carriers), 1.)

    def scene(self, t):
        """{"part": {number: pose}, "carrier": {number: pose}} of all that is in sight."""
        cell, s, out = self.cell, self.s, {"part": {}, "carrier": {}}

        def on(number, place, half):
            return abs((self.back[number] @ place[:, 3])[0]) <= s["spans"][number] / 2 - half

        for m in range(cell.carriers + 1):
            place = cell.carrier(m, t)
            if on(1, place, s["tray"] / 2):
                out["carrier"][m] = place
        for k in range(cell.count):
            grip = cell.grips[k] if k < len(cell.grips) else None
            place = cell.part(k, t)
            if (on(0, place, s["size"] / 2) if grip is None or t < grip[0]
                    else t < grip[1] or grip[3] in out["carrier"]):
                out["part"][k] = place
        return out

    def show(self, view, t):
        view.stage({}, self.hidden)
        self.copies.show(self.owner.Document, self.scene(t))

    def rest(self, view):
        """All is as in the document again."""
        self.copies.hide()
        view.stage({}, [])

    def work(self, view):
        """One photo more. view: shows a scene for a moment. Returns True at the end."""
        try:
            camera, time, number, height = self._work.send(self._seen)
        except StopIteration:
            self.record = self.cell.record()
            return True
        except stacking.Fault as fault:
            self.error = explain(fault)
            return True
        self._seen = self._photo(view, camera, time, number, height)
        return False

    def _photo(self, view, camera, time, number, height):
        found, owner = self.cameras[camera], self.owner
        before = robot.joints(owner)
        self.show(view, time)
        robot.put(owner, robot.shown(owner, self.cell.arm.at(time)[0]))
        try:
            image = robotcamera.look(owner.Document, found["eye"], found)
        finally:
            robot.put(owner, before)
            self.rest(view)
        if image is None:
            raise RuntimeError("no picture")
        floor = self.cell.high[1] + self.s["carrier"][2]
        tray = camera == 1 and height <= floor + 1e-6
        gray = cellvision.gray(image, self.numbers["noise"], self._random)
        known = cellvision.known(gray, found, height, self.s["carrier" if tray else "part"])
        last, _new, lost = cellvision.work(known, self.steps[camera])[-1]
        seen = None if lost else last.get("found")
        small = image.scaledToWidth(640, QtCore.Qt.SmoothTransformation)
        self.photos.append({
            "camera": camera, "time": time, "number": number, "tray": tray, "image": small,
            "moment": (time, number, height, tray),
            "corners": None if seen is None else last["corners"] / found["size"], "place": seen})
        if seen is None:
            self.lost = camera, (time, number, height, tray), cellvision.why(lost)
        return seen

    # --- what there is to show ---------------------------------------------------------------
    def photo(self, camera, time):
        """The last photo of a camera at a time, or None."""
        found = [p for p in self.photos if p["camera"] == camera and p["time"] <= time + 1e-9]
        return max(found, key=lambda p: p["time"]) if found else None

    def lights(self, time):
        """Whether the two light barriers are interrupted."""
        cell, s = self.cell, self.s
        one = any(abs(p[0] - s["light_in"]) < cell.reach[k] and abs(p[1]) < s["wides"][0] / 2
                  and p[2] < 20 for k in range(cell.count)
                  for p in [self.back[0] @ cell.part(k, time)[:, 3]])
        two = any(abs(cell.along(m, time) - s["light_out"]) < s["tray"] / 2
                  for m in range(cell.carriers + 1))
        return one, two

    # --- collisions --------------------------------------------------------------------------
    def clashes(self, gap=.05):
        """A generator: yields the share that is done; at last self.hits is there:
        [(time, one name, other name, [(body, pose)])], each pair at its first moment."""
        import numpy as np

        scene, cell = robotclash.Scene(self.owner), self.cell
        for _part in scene.build():
            yield 0.
        away = {o.Name for o in self.hidden}
        bodies, base, around, names = {}, {}, [], [*scene.names[:scene.count]]
        for obj, shape in scene.loose:  # each solid by itself: a mast hides much empty space
            if obj.Name in away:
                continue
            bare, place = robotclash._bare(shape)
            key, solids = robotclash._key(obj, bare), bare.Solids
            for n, solid in enumerate(solids if len(solids) < 30 else [bare]):
                around.append(robotclash._body([((key, n), solid, place)]))
                names.append(obj.Label)
        for key in ("part", "carrier"):
            obj = self.found[key]
            bare, place = robotclash._bare(cellplan.world(obj))
            bodies[key] = robotclash._body([(robotclash._key(obj, bare), bare, place)])
            base[key] = np.linalg.inv(self.s[key + "_frame"])
        everything = [*scene.bodies[:scene.count], *around, bodies["part"], bodies["carrier"]]
        first, one, still = len(everything) - 2, np.eye(4), range(scene.count, len(everything) - 2)
        pairs, hits = clash.Pairs(everything), {}
        names += [self.found["part"].Label, self.found["carrier"].Label]
        last, times = scene.count - 1, np.arange(0, cell.end, gap)
        for number, t in enumerate(times):
            links = scene.poses(cell.arm.at(t))[:, 0]
            now, k = self.scene(t), cell.held(t)
            watch = [(i, n, links[i], one) for i in range(1, scene.count) for n in still]
            watch += [(i, j, links[i], links[j]) for i, j in scene.own]
            for n, key in ((first, "part"), (first + 1, "carrier")):
                for which, place in now[key].items():
                    at, held = place @ base[key], key == "part" and which == k
                    watch += [(i, n, links[i], at) for i in range(1, scene.count)
                              if not held or i < last]
                    if held:
                        watch += [(n_, n, one, at) for n_ in still]
                        watch += [(0, n, links[0], at)]
            for i, j, a, b in watch:
                if (names[i], names[j]) not in hits and clash.boxes_meet(
                        everything[i], everything[j], a[None], b[None])[0] and pairs.meet(
                            i, j, a, b):
                    hits[names[i], names[j]] = float(t), names[i], names[j], [
                        (everything[i], a), (everything[j], b)]
            yield number / len(times)
        self.hits = sorted(hits.values(), key=lambda h: h[0])

    hits = lost = None


def explain(fault):
    reason, number = fault.args
    text = {"lost": tr("The camera does not find part {}. The cell stops."),
            "view": tr("The robot does not leave the camera's picture at part {}."),
            "reach": tr("The robot does not reach the place for part {}.")}[reason]
    return text.format("?" if number is None else number + 1)


def event_text(event):
    _time, what, number = event
    return tr(TEXTS[what]).format("" if number is None else number + 1)


# --- the log --------------------------------------------------------------------------------------------

def _table(path, head, rows):
    """For a spreadsheet, with the decimal sign of this computer."""
    comma = QtCore.QLocale().decimalPoint() == ","
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        out = csv.writer(file, delimiter=";" if comma else ",")
        out.writerow(head)
        for row in rows:
            out.writerow([(f"{v:.3f}".replace(".", ",") if comma else f"{v:.3f}")
                          if isinstance(v, float) else "" if v is None else v for v in row])


def log_folder(owner):
    """Beside the document, or None as long as that is not saved."""
    path = owner.Document.FileName
    return os.path.splitext(path)[0] + " " + tr("Log") if path else None


def write_log(run, folder):
    """Writes three tables: parts with corrections, speeds over time, and what happened."""
    import numpy as np

    os.makedirs(folder, exist_ok=True)
    three = lambda found: [float(found[0]), float(found[1]), math.degrees(found[2])]  # noqa: E731
    names = [a["name"] for a in robot.data(run.owner)["axes"]]
    rows = []
    for r in run.cell.rows:
        rows.append([r["part"] + 1, r["carrier"] + 1, r["level"] + 1, float(r["photo"]),
                     *three(r["seen"]), *three(r["grip"]), *three(r["place"]), *three(r["off"]),
                     *three(r["real"]), r["cycle"], r["fastest"], r["mean"], names[r["axis"]],
                     100 * r["share"]])
    spots = [" X [mm]", " Y [mm]", " " + tr("angle") + " [°]"]
    _table(os.path.join(folder, tr("Parts") + ".csv"), [
        tr("Part"), tr("Carrier"), tr("Layer"), tr("Photo") + " [s]",
        *(tr("Seen") + e for e in spots), *(tr("Correction pick") + e for e in spots),
        *(tr("Correction place") + e for e in spots), *(tr("Offset seen") + e for e in spots),
        *(tr("Offset in the model") + e for e in spots), tr("Cycle") + " [s]",
        tr("Tool, highest") + " [mm/s]", tr("Tool, mean") + " [mm/s]", tr("Fastest axis"),
        tr("of its limit") + " [%]"], rows)
    rec = run.record
    turn = robot.chain(run.owner).turn
    axes = np.where(turn, np.degrees(rec["axes"]), rec["axes"])
    rates = np.where(turn, np.degrees(rec["rates"]), rec["rates"])
    _table(os.path.join(folder, tr("Speeds") + ".csv"), [
        tr("Time") + " [s]", tr("Tool") + " [mm/s]",
        *(f"{n} [{'°' if t else 'mm'}]" for n, t in zip(names, turn)),
        *(f"{n} [{'°' if t else 'mm'}/s]" for n, t in zip(names, turn)),
        tr("Belt 1") + " [mm/s]", tr("Belt 2") + " [mm/s]"],
        ([float(x) for x in (t, v, *a, *r, b, c)] for t, v, a, r, b, c in zip(
            rec["times"], rec["speed"], axes, rates, *rec["belts"])))
    _table(os.path.join(folder, tr("Events") + ".csv"), [tr("Time") + " [s]", tr("Event")],
           ([e[0], event_text(e)] for e in run.cell.events))
    return folder


def summary(run):
    """(largest offset in mm, in degrees, mean time for a part) as the cameras saw it."""
    rows = [r for r in run.cell.rows if r["level"]] or run.cell.rows
    cycles = [r["cycle"] for r in run.cell.rows if r["cycle"]]
    return (max(math.hypot(*r["off"][:2]) for r in rows),
            max(abs(math.degrees(r["off"][2])) for r in rows),
            sum(cycles) / len(cycles) if cycles else None)


