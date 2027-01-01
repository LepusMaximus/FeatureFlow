# SPDX-License-Identifier: LGPL-2.1-or-later
"""A robot cell that stacks parts on carriers, with belts, light barriers and fixed cameras.

Kept in the document are the numbers of the cell, at its robot, and the parts that can be seen.
A run is worked out anew each time. The cameras look at pictures of the 3D view: the robot only
knows where a part lies from what is found in them.
"""
import csv
import json
import math
import os

import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtCore, QtGui

from . import cellparts, robot, robotcamera, simulation
from .catalog import N, tr
from .solver import spot, stacking

V = App.Vector
CELL = "FeatureFlowCell"
# name, title, unit, usual, lowest, highest
NUMBERS = [
    ("long", N("Part: length"), "mm", 230., 60., 260.),
    ("wide", N("Part: width"), "mm", 110., 40., 200.),
    ("high", N("Part: height"), "mm", 10., 2., 20.),
    ("stack", N("Parts on each carrier"), "", 2, 1, 3),
    ("speed_in", N("Speed of belt 1"), "mm/s", 400., 20., 600.),
    ("speed_out", N("Speed of belt 2"), "mm/s", 500., 20., 600.),
    ("scatter", N("Parts lie off the middle by up to"), "mm", 20., 0., 30.),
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
BELT_Z, CARRIER_Z, TRAVEL, LIFT = 60., 15., 190., 50.
X0, Y0 = 350., 330.  # where the robot picks and, on the other side, places
PARTS, CARRIERS = 10, 5  # so many at once are in sight
LIGHT, TABLE = (.90, .91, .93), (.74, .76, .79)
TEXTS = {
    "belt1_on": N("Belt 1 runs"), "belt1_off": N("Belt 1 stands"),
    "light1": N("Light barrier 1: part {}"), "photo1": N("Camera 1: photo of part {}"),
    "belt2_on": N("Belt 2 runs"), "belt2_off": N("Belt 2 stands"),
    "light2": N("Light barrier 2: carrier {}"), "pinned": N("Carrier {} is in its place"),
    "photo2": N("Camera 2: photo"), "grip": N("Part {} taken"), "release": N("Part {} put down"),
}


def usual():
    return {key: value for key, _title, _unit, value, _low, _high in NUMBERS}


def data(owner):
    """The numbers of the cell, or None for a robot without one."""
    text = getattr(owner, CELL, "") if owner is not None else ""
    return json.loads(text) if text else None


# --- how the cell is laid out -------------------------------------------------------------------

def layout(found):
    """Places that follow from the numbers."""
    size = math.hypot(found["long"], found["wide"])
    tray = found["long"] + 60, found["wide"] + 60, CARRIER_Z
    # So that a part comes to rest below the camera: the belts run on after the signal.
    brake = [stacking.brake(found[k]) for k in ("speed_in", "speed_out")]
    light_in = X0 + (size + min(found["long"], found["wide"])) / 4 - brake[0]
    out = {"belt_z": BELT_Z, "pick": [X0, Y0], "place": [X0, -Y0], "travel": TRAVEL, "lift": LIFT,
           "part": (found["long"], found["wide"], found["high"]), "carrier": tray,
           "pitch_in": size + 190, "pitch_out": tray[0] + 160, "size": size,
           "light_in": light_in, "light_out": X0 + tray[0] / 2 - brake[1] - 3,
           "turn": math.radians(found["turn"]), "play_turn": math.radians(found["play_turn"]),
           "belt": size + 2 * found["scatter"] + 20}
    return dict(found, **out)


def cameras(found):
    """[camera 1, camera 2]: each with its place in the document, angle, size and distance."""
    size, pixels, high = math.hypot(found["long"], found["wide"]), (2448, 2048), 850.
    far = high - BELT_Z - found["high"]
    wide = (size + 2 * found["scatter"] + 40) * pixels[0] / pixels[1]
    return [{"place": [X0, y, high, 0., 0., 180.], "size": pixels, "distance": far,
             "angle": math.degrees(2 * math.atan(wide / 2 / far))} for y in (Y0, -Y0)]


def eye(camera):
    return robot._placement(camera["place"])


def on_plane(camera, pixels, height):
    """Places in the document of points in a picture that lie at a height."""
    import numpy as np

    f, (wide, high) = robotcamera.focal(camera), camera["size"]
    pose = robot._matrix(eye(camera))
    ways = np.column_stack([(pixels[:, 0] - wide / 2) / f, (pixels[:, 1] - high / 2) / f,
                            np.ones(len(pixels))]) @ pose[:3, :3].T
    return pose[:3, 3] + ways * ((height - pose[2, 3]) / ways[:, 2])[:, None]


def in_picture(camera, points, height):
    """Pixels of places in the document, for drawing over a picture."""
    import numpy as np

    f, (wide, high) = robotcamera.focal(camera), camera["size"]
    seen = np.column_stack([points, np.full(len(points), height), np.ones(len(points))]) @ (
        np.linalg.inv(robot._matrix(eye(camera))).T)
    return seen[:, :2] / seen[:, 2:3] * f + [wide / 2, high / 2]


def measure(image, camera, height, size, noise=0., random=None):
    """What a photo says: {place: (x, y, angle), corners in pixels} or None.

    Only the picture, where the camera is and how high the surface lies are known here.
    """
    import numpy as np

    image = image.convertToFormat(QtGui.QImage.Format_Grayscale8)
    gray = np.frombuffer(image.constBits(), np.uint8).reshape(
        image.height(), image.bytesPerLine())[:, :image.width()].astype(np.float32)
    if noise and random is not None:
        gray = np.clip(np.round(gray + random.normal(0, noise, gray.shape)), 0, 255)
    corners = spot.rectangle(gray)
    if corners is None:
        return None
    places = on_plane(camera, corners, height)
    long, wide = (np.linalg.norm(places[a] - places[b]) for a, b in ((0, 1), (1, 2)))
    if abs(long - size[0]) > 2 or abs(wide - size[1]) > 2:
        return None  # something else, or the part is not free
    x, y, _z = places.mean(0)
    way = (places[1] - places[0]) + (places[2] - places[3])
    return {"place": (x, y, stacking.half(math.atan2(way[1], way[0]))), "corners": corners}


# --- the cell in the document --------------------------------------------------------------------

def _build(owner, group, found):
    """Adds everything that stands still. Returns where the belts begin and end."""
    s, cams = layout(found), cameras(found)
    wide_in, wide_out, tray = s["belt"], s["carrier"][1] + 40, s["carrier"][0]
    ends = (X0 - 2.9 * s["pitch_in"] + 80, X0 + s["size"] / 2 + 90,
            X0 - 2.45 * s["pitch_out"], X0 + 2.45 * s["pitch_out"])
    low, high = min(ends) - 60, max(ends) + 60
    _add(owner, group, tr("Base"), [
        (cellparts.box((low + high) / 2, 0, -20, high - low, 1330, 20), TABLE)])

    def add(kind, label, sizes, x, y, turn=0.):
        group.addObject(cellparts.add(owner.Document, kind, sizes, (x, y, 0), label, turn))

    for y, begin, end, wide, label in (
            (Y0, ends[0], ends[1], wide_in, tr("Belt 1, parts")),
            (-Y0, ends[2], ends[3], wide_out, tr("Belt 2, carriers"))):
        add("belt", label, {"length": end - begin, "width": wide, "height": BELT_Z},
            (begin + end) / 2, y)
    for y, begin, long, wide in ((Y0, ends[0], s["size"] + 50, wide_in),
                                 (-Y0, ends[2], tray + 40, wide_out),
                                 (-Y0, ends[3] - tray - 40, tray + 40, wide_out)):
        add("cover", tr("Cover"), {"length": long, "width": wide, "height": BELT_Z + 75.},
            begin + long / 2, y)
    add("light", tr("Light barrier 1"), {"width": wide_in, "height": BELT_Z}, s["light_in"], Y0)
    add("light", tr("Light barrier 2"), {"width": wide_out, "height": BELT_Z}, s["light_out"], -Y0)
    for cam, label, turn in zip(cams, (tr("Camera 1"), tr("Camera 2")), (0., 180.)):
        add("camera", label, {"width": 590., "height": cam["place"][2]}, *cam["place"][:2], turn)
    return ends


def _add(owner, group, label, bodies):
    obj = owner.Document.addObject("Part::Feature", "CellPart")
    obj.Label = label
    group.addObject(obj)
    robot._dress(obj, bodies)
    obj.ViewObject.DisplayMode = "Shaded"
    return obj


def _fill(owner, group, found):
    """Makes everything around the robot. Returns the names of the things that move."""
    doc, s = owner.Document, layout(found)
    for obj in list(group.Group):
        doc.removeObject(obj.Name)
    ends = _build(owner, group, found)
    size = dict(zip(("length", "width", "height"), s["carrier"]))
    trays = [cellparts.add(doc, "carrier", size, label=tr("Carrier") + f" {i + 1}")
             for i in range(CARRIERS)]
    for obj in trays:
        group.addObject(obj)
    parts = [_add(owner, group, tr("Part") + f" {i + 1}", [
        (cellparts.plate(*s["part"], .5), LIGHT)]) for i in range(PARTS)]
    return [o.Name for o in parts], [o.Name for o in trays], ends


def create(found=None, doc=None):
    """A new cell in a document of its own, unless one without parts is open."""
    found = dict(usual(), **(found or {}))
    doc = doc or App.ActiveDocument
    if doc is None or doc.Objects:
        doc = App.newDocument(tr("Stacking Cell"))
    owner = robot.create("scara", {"arm1": 350., "arm2": 300., "stroke": 200., "height": 330.,
                                   "cups": 150.}, doc)

    def make():
        group = doc.addObject("App::DocumentObjectGroup", "Cell")
        group.Label = tr("Stacking Cell")
        owner.addProperty("App::PropertyString", CELL, "FeatureFlow")
        owner.setEditorMode(CELL, 2)
        _store(owner, group, found)

    simulation._undoable(doc, tr("Stacking Cell"), make)
    return owner


def view_all():
    """From the front of the robot, where neither camera's mast hides it."""
    view = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument else None
    if hasattr(view, "setCameraOrientation"):
        back = V(1., -.38, .85).normalize()
        right = V(0, 0, 1).cross(back)
        view.setCameraOrientation(App.Rotation(right, back.cross(right), back, "ZXY"))
        Gui.SendMsgToActiveView("ViewFit")


def _store(owner, group, found):
    parts, trays, ends = _fill(owner, group, found)
    info = {"numbers": found, "group": group.Name, "parts": parts, "carriers": trays, "ends": ends}
    setattr(owner, CELL, json.dumps(info, sort_keys=True))
    seeds = _seeds(owner)
    robot._store(owner, dict(robot.data(owner), home=robot.shown(owner, seeds[2])))
    robot.put(owner, robot.data(owner)["home"])
    setattr(owner, CELL, json.dumps(dict(info, seeds=[q.tolist() for q in seeds]), sort_keys=True))
    run = Run(owner, 1)
    run.put(run.scene(0.))


def change(owner, numbers):
    """New numbers. Parts, belts and cameras are made anew."""
    info = data(owner)
    group = owner.Document.getObject(info["group"])
    robot.undoable(owner, tr("Stacking Cell"), lambda: _store(owner, group, dict(
        info["numbers"], **numbers)))


def in_place(owner):
    info = data(owner)
    return all(owner.Document.getObject(n) for n in (
        info["group"], *info["parts"], *info["carriers"]))


# --- whether the robot is in a picture ---------------------------------------------------------------

def _cloud(shape, gap=30.):
    """Points all over the surface."""
    import numpy as np

    points, triangles = shape.tessellate(1.)
    a, b, c = np.array([tuple(p) for p in points])[np.array(triangles).T]
    size = np.linalg.norm(np.stack([b - a, c - a, c - b]), axis=2).max(0)
    out = []
    for n in np.unique(np.ceil(size / gap).astype(int)):
        on = np.ceil(size / gap).astype(int) == n
        for i in range(n + 1):
            for j in range(n + 1 - i):
                out.append(a[on] + (b - a)[on] * i / n + (c - a)[on] * j / n)
    _same, first = np.unique(np.round(np.concatenate(out) / 5), axis=0, return_index=True)
    return np.concatenate(out)[first]


class Sight:
    """Tells whether the robot, or the part in its gripper, is in a camera's picture."""

    MARGIN = 40  # pixels

    def __init__(self, owner, found):
        import numpy as np

        info, doc = robot.data(owner), owner.Document
        self.chain, self.foot = robot.chain(owner), robot._matrix(owner.getGlobalPlacement())
        # The links in the document have moved: back to where they are at zero.
        self.clouds = []
        for names in info["links"]:
            shape = doc.getObject(names[0]).Shape.copy()
            shape.Placement = robot._placement(info["zero"][names[0]])
            self.clouds.append(_cloud(shape))
        a, b, c = layout(found)["part"]
        self.part = np.array([(x, y, z) for x in np.linspace(-a / 2, a / 2, 9)
                              for y in np.linspace(-b / 2, b / 2, 6) for z in (0, c)])
        self.cameras = cameras(found)
        self.back = [np.linalg.inv(robot._matrix(eye(c))) for c in self.cameras]

    def clear(self, camera, axes, held=None):
        links = self.chain.links(axes)
        found, back = self.cameras[camera], self.back[camera] @ self.foot
        f, (wide, high) = robotcamera.focal(found), found["size"]
        clouds = list(zip(links, self.clouds))
        if held is not None:
            clouds.append((links[-1] @ self.chain.tool @ held, self.part))
        for link, cloud in clouds[1:]:  # the foot stands still, beside the pictures
            move = back @ link
            p = cloud @ move[:3, :3].T + move[:3, 3]
            p = p[p[:, 2] > 1]
            if ((abs(p[:, 0]) * f < p[:, 2] * (wide / 2 + self.MARGIN))
                    & (abs(p[:, 1]) * f < p[:, 2] * (high / 2 + self.MARGIN))).any():
                return False
        return True


def _seeds(owner):
    """Axes over the place to pick, over the place to put down, and beside both pictures."""
    import numpy as np

    found = data(owner)["numbers"]
    s, arm, sight = layout(found), robot.chain(owner), Sight(owner, found)
    back, down = np.linalg.inv(robot._matrix(owner.getGlobalPlacement())), np.diag([1., -1, -1, 1])
    out = []
    for place in (s["pick"], s["place"]):
        q, miss = arm.solve(back @ stacking.flat(*place, TRAVEL, 0.) @ down, np.array(
            [math.atan2(place[1], place[0]) - .7, 1.4, 20., 0.]))
        if q is None or miss > 1e-4:
            raise robot.Unfit(tr("The robot does not reach both belts."))
        out.append(q)
    best, held = None, robot._matrix(App.Placement(V(0, 0, s["part"][2]), App.Rotation(
        V(1, 0, 0), 180)))
    for one in np.radians(np.arange(-60., 61., 5.)):
        for two in np.radians(np.arange(60., 141., 5.)):
            q = np.array([one, two, out[0][2], -one - two])
            far = max(np.abs(q - p)[:2].max() for p in out)
            if (best is None or far < best[0]) and all(
                    sight.clear(c, q, held) for c in (0, 1)):
                best = far, q
    if best is None:
        raise robot.Unfit(tr("The robot finds no place outside both pictures."))
    return [*out, best[1]]


# --- a run -------------------------------------------------------------------------------------------

class Run:
    """Some parts, one after the other. work() goes on with it, photo by photo."""

    def __init__(self, owner, count):
        import numpy as np

        self.owner, info = owner, data(owner)
        self.found, self.count = info["numbers"], count
        self.s, self.cameras, self.ends = layout(self.found), cameras(self.found), info["ends"]
        sight = Sight(owner, self.found)
        doc = owner.Document
        self.pools = [[doc.getObject(n) for n in info[k]] for k in ("parts", "carriers")]
        self.home = {o: App.Placement(o.Placement) for pool in self.pools for o in pool}
        for obj in self.home:  # after opening a file, hidden parts have no surfaces yet
            if not obj.ViewObject.Visibility:
                obj.ViewObject.Visibility = True
                obj.ViewObject.Visibility = False
        chain = robot.chain(owner)
        self.cell = stacking.Cell(
            chain, robot._matrix(owner.getGlobalPlacement()), robot.inner(
                owner, robot.data(owner)["home"]), [np.array(q) for q in info["seeds"]], self.s,
            count, sight.clear)
        self.photos = []  # [{camera, time, image (small), corners (0 to 1), number, place}]
        self.record = self.error = None
        self._random = np.random.default_rng(self.found["seed"])
        self._work, self._seen = self.cell.run(), None

    def share(self):
        return min(len(self.photos) / (2 * self.count + self.cell.carriers), 1.)

    def scene(self, t):
        """{object: its place at a time, or None while it is not to be seen}."""
        cell, s, out = self.cell, self.s, {o: None for pool in self.pools for o in pool}
        begin_in, _end, begin_out, end_out = self.ends
        for pool, count, where, half, begin in (
                (self.pools[0], cell.count, cell.part, s["size"] / 2, begin_in),
                (self.pools[1], cell.carriers + 1, cell.carrier, s["carrier"][0] / 2, begin_out)):
            for k in range(count):
                place = where(k, t)
                if begin + half <= place[0, 3] <= end_out - half:
                    out[pool[k % len(pool)]] = robot._from_matrix(place)
        return out

    def put(self, scene):
        """Moves the parts in the document itself: how the cell looks at rest."""
        for obj, place in scene.items():
            obj.ViewObject.Visibility = place is not None
            if place is not None:
                obj.Placement = place
                obj.purgeTouched()

    def moved(self, scene):
        """(how far each part has moved from its place in the document, what is hidden)."""
        return ({o: p.multiply(self.home[o].inverse()) for o, p in scene.items() if p is not None},
                [o for o, p in scene.items() if p is None])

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
        import numpy as np

        found, owner = self.cameras[camera], self.owner
        before = robot.joints(owner)
        view.stage(*self.moved(self.scene(time)))
        robot.put(owner, robot.shown(owner, self.cell.arm.at(time)[0]))
        try:
            image = robotcamera.look(owner.Document, eye(found), found)
        finally:
            robot.put(owner, before)
            view.stage({}, [])
        if image is None:
            raise RuntimeError("no picture")
        floor = BELT_Z + CARRIER_Z
        tray = camera == 1 and height <= floor + 1e-6
        seen = measure(image, found, height, self.s["carrier" if tray else "part"],
                       self.found["noise"], self._random)
        small = image.scaledToWidth(640, QtCore.Qt.SmoothTransformation)
        self.photos.append({
            "camera": camera, "time": time, "number": number, "tray": tray, "image": small,
            "corners": None if seen is None else seen["corners"] / np.array(found["size"]),
            "place": None if seen is None else seen["place"]})
        return None if seen is None else seen["place"]

    # --- what there is to show ---------------------------------------------------------------
    def photo(self, camera, time):
        """The last photo of a camera at a time, or None."""
        found = [p for p in self.photos if p["camera"] == camera and p["time"] <= time + 1e-9]
        return max(found, key=lambda p: p["time"]) if found else None

    def lights(self, time):
        """Whether the two light barriers are interrupted."""
        cell, s = self.cell, self.s
        one = any(abs(p[0, 3] - s["light_in"]) < cell.reach[k] and p[2, 3] < BELT_Z + 20 and p[1, 3]
                  > 0 for k in range(cell.count) for p in [cell.part(k, time)])
        two = any(abs(cell.carrier(m, time)[0, 3] - s["light_out"]) < s["carrier"][0] / 2
                  for m in range(cell.carriers + 1))
        return one, two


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


