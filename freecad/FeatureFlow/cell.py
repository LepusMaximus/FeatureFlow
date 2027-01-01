# SPDX-License-Identifier: LGPL-2.1-or-later
"""The sequence of a robot with belts, light barriers, indexing tables and cameras, as steps put
together by the user, and its runs.

Kept in the document, at the robot, are the steps, what comes on which belt, and the steps of the
image processing. Everything else is measured on the parts as they stand (cellplan). A run is
worked out anew each time. The cameras look at pictures of the 3D view: the robot only knows
where a part lies from what is found in them.
"""
import csv
import math
import os

import FreeCAD as App
from PySide import QtCore

from . import cellplan, celltable, cellvision, robot, robotcamera, robotclash, simulation
from .catalog import N, tr
from .cellcopies import Copies
from .cellplan import data
from .solver import clash, sequence
from .solver.line import HAND, passes, span, stop_of

V = App.Vector
# name, title, unit, usual, lowest, highest
NUMBERS = [
    ("ptp", N("Robot: speed on free ways"), "%", 100., 5., 100.),
    ("lin", N("Robot: speed up and down"), "mm/s", 250., 10., 1000.),
    ("slip", N("Parts slip in the gripper by up to"), "mm", 0., 0., 2.),
    ("repeat", N("Robot: repeats a place to within"), "mm", .02, 0., 1.),
    ("noise", N("Cameras: noise"), "", 1.5, 0., 10.),
    ("seed", N("Start number for chance"), "", 1, 1, 9999),
]
# kind: (title, what it does, usual settings)
STEPS = {
    "belt": (N("Run a Belt"), N(
        "The belt starts. It stops as soon as something interrupts the light barrier, or after a "
        "way. The next step begins at once; photos, picking and placing wait by themselves until "
        "the belt below stands."), {"belt": "", "until": "", "way": 300.}),
    "photo": (N("Photo"), N(
        "A camera takes a picture, and the image processing finds out where the thing lies. If the "
        "robot is in the picture of a fixed camera, it moves aside first. The camera on the robot goes "
        "to where it sees the thing."), {"camera": "", "thing": "", "joints": []}),
    "pick": (N("Pick"), N(
        "The robot takes what the camera has found, or what lies at a fixed place."),
        {"at": "", "point": [0., 0., 0., 0.], "span": 0}),
    "place": (N("Place"), N(
        "The robot puts its part on what the camera has found, or at a fixed place. If something "
        "lies there already, the part comes on top of it. In a pattern each part gets the next place."),
        {"at": "", "point": [0., 0., 0., 0.], "x": 0., "y": 0., "turn": 0., "nx": 1, "ny": 1,
         "dx": 100., "dy": 100., "span": 0}),
    "move": (N("Move"), N("The robot moves to where it was when this step was made."),
             {"joints": [], "line": False}),
    "wait": (N("Wait"), N("Nothing new begins for this time."), {"time": 1.}),
    "repeat": (N("Repeat"), N("All steps down to “End of the repetition” come several times."),
               {"times": 2}),
    "end": (N("End of the Repetition"), "", {}),
}
TEXTS = {
    "belt_on": N("{} runs"), "belt_off": N("{} stands"), "light": N("{}: interrupted"),
    "pinned": N("{}: pulled into its place"), "photo": N("{}: photo"), "grip": N("{} taken"),
    "release": N("{} put down"), "turn": N("{} goes on"),
}
FAULTS = {
    "hand": N("The robot does not know where to take the photo. Move it to where its camera sees the "
              "part, and take that place over in the step."),
    "stuck": N("{} cannot go on: a place is still empty, or still full, and nobody is at work there."),
    "full_table": N("There is no free place on {} any more. Somebody must take the parts off."),
    "bare_table": N("Nothing comes to this stop of {}."),
}


def numbers(owner):
    """The numbers of robot and cameras."""
    known = {key: value for key, _title, _unit, value, _low, _high in NUMBERS}
    return dict(known, **{k: v for k, v in (data(owner) or {}).get("numbers", {}).items()
                          if k in known})


def _keep(owner, title, **new):
    info = data(owner) or {"steps": []}
    robot.undoable(owner, title, lambda: cellplan.store(owner, dict(info, **new)))


def change(owner, new):
    _keep(owner, tr("Sequence"), numbers=dict(numbers(owner), **new))


# --- the steps -----------------------------------------------------------------------------------------

def steps(owner):
    """[{kind, settings}], with all settings also if the file is older."""
    return [dict(STEPS[s["kind"]][2], **s) for s in (data(owner) or {}).get("steps", ())
            if s.get("kind") in STEPS]


def set_steps(owner, found):
    _keep(owner, tr("Sequence"), steps=found)


def suggest(owner, kind, before):
    """A new step that suits those before it."""
    doc, step = owner.Document, {"kind": kind, **{
        k: list(v) if isinstance(v, list) else v for k, v in STEPS[kind][2].items()}}
    here = [s for s in before if s["kind"] == kind]
    if kind == "belt":
        belts = cellplan.standard(doc, "belt")
        fresh = [b for b in belts if b.Name not in [s["belt"] for s in here]]
        for belt in (fresh or belts)[:1]:
            lights = cellplan.lights_of(belt)
            step.update(belt=belt.Name, until=lights[0].Name if lights else "")
    elif kind == "photo":
        cameras = cellplan.standard(doc, "camera")
        fresh = [c for c in cameras if c.Name not in [s["camera"] for s in here]]
        # The camera over the belt that was just started, if there is one.
        last = next((doc.getObject(s["belt"]) for s in reversed(before) if s["kind"] == "belt"), None)
        over = [c for c in fresh or cameras if last is not None and cellplan.over(
            last, c.getGlobalPlacement().Base)]
        for camera in (over or fresh or cameras)[:1]:
            step["camera"] = camera.Name
        if robotcamera.data(owner) and not fresh:
            step["camera"] = HAND
    elif kind in ("pick", "place"):
        last = next((s for s in reversed(before) if s["kind"] in ("photo", "pick", "place")), None)
        if last is not None and last["kind"] == "photo":
            step["at"] = last["camera"]
        elif kind == "place":
            used = [s["at"] for s in before if s["kind"] == "pick"]
            photo = next((s["camera"] for s in reversed(before) if s["kind"] == "photo"
                          and s["camera"] not in used), "")
            step["at"] = photo
        if kind == "place" and not step["at"]:  # a table to which nobody brings anything yet
            took = stop_of(last["at"]) if last else None
            step["at"] = next((f"{t.Name}#1" for t in cellplan.standard(doc, "table") if (
                1 not in worked(t))), "") if last and not took else ""
        if not step["at"]:
            step["point"] = here_now(owner)
    elif kind == "move":
        step["joints"] = robot.joints(owner)
    return step


def here_now(owner):
    """[x, y, z, angle] of the tool in the document."""
    place = robot._matrix(owner.getGlobalPlacement()) @ robot.chain(owner).tip(
        robot.inner(owner, robot.joints(owner)))
    x, y, angle = sequence.spot(place)
    return [round(float(v), 2) for v in (x, y, place[2, 3], math.degrees(angle))]


def label(owner, name):
    where = stop_of(name)
    if where:
        return tr("{}, stop {}").format(label(owner, where[0]), where[1])
    if name == HAND:
        return tr("Camera on the robot")
    obj = owner.Document.getObject(name or "")
    return obj.Label if obj is not None else "?"


def stops_text(stops):
    """“1” or “1 and 2”"""
    stops = [str(k) for k in stops]
    return stops[0] if len(stops) == 1 else tr("{} and {}").format(", ".join(stops[:-1]), stops[-1])


def describe(owner, step):
    """One line for the list."""
    kind, of = step["kind"], lambda name: label(owner, name)
    where = stop_of(step["at"]) if kind in ("pick", "place") else None
    if where:
        table = owner.Document.getObject(where[0])
        stops = stops_text(span(step, celltable.data(table))) if table is not None else where[1]
        return (tr("Take from {}, stop {}") if kind == "pick" else tr("Put on {}, stop {}")).format(
            of(where[0]), stops)
    if kind == "belt":
        return tr("{} runs until {}").format(of(step["belt"]), of(step["until"])) if (
            step["until"]) else tr("{} runs {}").format(
                of(step["belt"]), simulation.text(step["way"], "mm"))
    if kind == "photo":
        return tr("Photo with {}").format(of(step["camera"]))
    if kind in ("pick", "place"):
        where = tr("where {} sees it").format(of(step["at"])) if kind == "pick" else tr(
            "on what {} sees").format(of(step["at"]))
        if not step["at"]:
            where = "X {}, Y {}".format(*(simulation.fixed(v, 0) for v in step["point"][:2]))
        text = (tr("Pick {}") if kind == "pick" else tr("Place {}")).format(where)
        if kind == "place" and step["nx"] * step["ny"] > 1:
            text += f", {step['nx']} × {step['ny']}"
        return text
    if kind == "move":
        return tr("Move on a line") if step["line"] else tr("Move to a point")
    if kind == "wait":
        return tr("Wait {}").format(simulation.text(step["time"], "s"))
    return tr("Repeat {} times").format(step["times"]) if kind == "repeat" else tr(STEPS[kind][0])


def crew(owner):
    """The robots that work together with this one, because they share a table; itself first."""
    names = {o: {w[0] for st in steps(o) if st["kind"] in ("pick", "place")
                 for w in [stop_of(st["at"])] if w} for o in robot.robots(owner.Document)}
    out, known = [owner], set(names.get(owner, ()))
    grown = True
    while grown:
        grown = False
        for other, tables in names.items():
            if other not in out and tables & known:
                out.append(other)
                known |= tables
                grown = True
    return out


def worked(table, kinds=("pick", "place")):
    """The stops at which robots are at work."""
    found = celltable.data(table)
    return {k for o in robot.robots(table.Document) for st in steps(o)
            if st["kind"] in kinds and (stop_of(st["at"]) or "")[:1] == (table.Name,)
            for k in span(st, found)}


def _at_table(owner, step, where, wrong, s):
    """What is wrong with picking or placing at a stop, or None."""
    name, stop = where
    table = s["tables"].get(name)
    if table is None:
        return tr("Choose a table.")
    if wrong.get(name):
        return wrong[name]
    if stop > table["many"]:
        return tr("The table has only {} stops.").format(table["many"])
    if step["kind"] == "place":
        return None
    obj = owner.Document.getObject(name)
    puts, takes = worked(obj, ("place",)), worked(obj, ("pick",))
    if not puts:
        return tr("No robot puts anything on this table yet.")
    for begin in sorted(puts):
        if passes(table, begin, takes)[0] is None:
            return tr("With this feed, parts from stop {} never come to stop {}.").format(
                begin, stops_text(sorted(takes)))
    return None


def faults(owner, found, wrong, s):
    """{number of a step: what is wrong with it}, before anything runs."""
    out, photos, open_, hand = {}, set(), [], False
    for n, step in enumerate(found):
        kind, text = step["kind"], None
        if kind == "belt":
            light = s["lights"].get(step["until"])
            if step["belt"] not in s["belts"]:
                text = tr("Choose a belt.")
            elif step["until"] and light is None:
                text = wrong.get(step["until"]) or tr("Choose a light barrier.")
            elif step["until"] and light["belt"] != step["belt"]:
                text = tr("This light barrier stands at another belt.")
            elif step["until"] and s["belts"][step["belt"]]["thing"] is None and not any(
                    p["kind"] == "place" for p in found):
                text = tr("Nothing comes on this belt. Choose what in the card above.")
            else:
                text = wrong.get(step["belt"]) or wrong.get(step["until"])
        elif kind == "photo":
            if step["camera"] == HAND:
                if robotcamera.data(owner) is None:
                    text = tr("There is no camera on the robot yet. “Camera” in the command bar puts one "
                              "there.")
                elif step["joints"] and len(step["joints"]) != len(robot.joints(owner)):
                    text = tr("Take the place over from the robot again.")
            elif step["camera"] not in s["cameras"]:
                text = tr("Choose a camera.")
            elif any(p["kind"] == "measure" for p in vision(owner, step["camera"], s)) and any(
                    not s["forms"][s["belts"][b]["thing"]].plain
                    for b in s["cameras"][step["camera"]]["belts"] if s["belts"][b]["thing"]):
                text = tr("The image processing of this camera finds rectangles only. In its window, "
                          "“Usual Steps” suits it to the part.")
            photos.add(step["camera"])
        elif kind in ("pick", "place"):
            where = stop_of(step["at"])
            if where:
                text = _at_table(owner, step, where, wrong, s)
            elif step["at"] and step["at"] not in photos:
                text = tr("This camera has taken no photo yet. Put a photo before this step.")
            if text is None and kind == "pick" and hand and not open_:
                text = tr("There is a part in the gripper already.")
            if text is None and kind == "place" and not hand and not open_:
                text = tr("There is nothing in the gripper yet.")
            hand = kind == "pick"
        elif kind == "move" and len(step["joints"]) != len(robot.joints(owner)):
            text = tr("Take the place over from the robot again.")
        elif kind == "repeat":
            open_.append(n)
        elif kind == "end":
            if open_:
                open_.pop()
            else:
                text = tr("There is no repetition that could end here.")
        if text:
            out[n] = text
    return out


def amount(found, s):
    """(parts put down in one run, number of the repetition that makes a stack higher or None)."""
    parts, higher, open_ = 0, None, []
    for n, step in enumerate(found):
        if step["kind"] == "repeat":
            open_.append(n)
        elif step["kind"] == "end":
            del open_[-1:]
        elif step["kind"] == "place":
            parts += math.prod(found[k]["times"] for k in open_)
            # Each comes on the one before, as long as the belt below does not run on.
            below = s["cameras"].get(step["at"], {}).get("belts", ())
            if open_ and below and step["nx"] * step["ny"] == 1:
                end = next((k for k in range(n, len(found)) if found[k]["kind"] == "end"), len(found))
                if not any(p["kind"] == "belt" and p["belt"] in below for p in found[open_[-1]:end]):
                    higher = open_[-1]
    return parts, higher


def levels(found):
    """How deep each step is inside of repetitions."""
    out, deep = [], 0
    for step in found:
        if step["kind"] == "end":
            deep = max(deep - 1, 0)
        out.append(deep)
        deep += step["kind"] == "repeat"
    return out


# --- the cameras ----------------------------------------------------------------------------------------

def usual_steps(owner, s=None):
    """What a new camera begins with: it suits the things that there are."""
    s = s or cellplan.measure(owner)[0]
    return cellvision.usual(not all(form.plain for form in s["forms"].values()))


def vision(owner, camera, s=None):
    """The image processing of a camera."""
    return (data(owner) or {}).get("vision", {}).get(camera) or usual_steps(owner, s)


def set_vision(owner, camera, found):
    _keep(owner, tr("Image Processing"), vision=dict(
        (data(owner) or {}).get("vision", {}), **{camera: found}))


def view_all():
    """From the front of the robot, where neither camera's mast hides it."""
    back = V(1., -.38, .85).normalize()
    right = V(0, 0, 1).cross(back)
    if App.ActiveDocument:
        robot.fit(App.ActiveDocument.Name, App.Rotation(right, back.cross(right), back, "ZXY"))


# --- a run -------------------------------------------------------------------------------------------

def copies(owner, s):
    return Copies({name: (owner.Document.getObject(name), frame)
                   for name, frame in s["frames"].items()})


def hidden(owner, s):
    """What a run hides in the document, because it shows copies of it."""
    doc = owner.Document
    old = [doc.getObject(n) for n in (data(owner) or {}).get("hide", ())]
    return [doc.getObject(n) for n in s["things"]] + [
        o for o in old if o is not None and o.Name not in s["things"]]


def start(owner, rounds):
    """A run of the sequence. Robots that share a table run together."""
    from . import cellline

    return cellline.LineRun(owner, rounds) if cellline.needed(owner) else Run(owner, rounds)


class Run:
    """The steps, some times over. work() goes on with it, photo by photo."""

    def __init__(self, owner, rounds):
        import numpy as np

        self.owner, self.numbers = owner, numbers(owner)
        s, wrong = cellplan.measure(owner)
        self.s, self.cameras = s, s["cameras"]
        self.steps = steps(owner)
        bad = faults(owner, self.steps, wrong, s)
        if bad:
            self.bad = min(bad)
            raise robot.Unfit(tr("Step {}: {}").format(min(bad) + 1, bad[min(bad)]))
        used = {p["camera"] for p in self.steps if p["kind"] == "photo"}
        for name in [n for n in s["cameras"] if n not in used]:
            del s["cameras"][name]
        s.update(self.numbers)
        self.back = {n: np.linalg.inv(b["frame"]) for n, b in s["belts"].items()}
        self.help = cellplan.Help(owner, s)
        self.hidden = hidden(owner, s)
        self.copies = copies(owner, s)
        self.cell = sequence.Cell(
            robot.chain(owner), robot._matrix(owner.getGlobalPlacement()), robot.inner(
                owner, robot.data(owner)["home"]), s, self.steps, rounds, self.help)
        self.many = self._count(self.cell.tree) * rounds
        self.photos = []  # [{camera, time, image (small), corners (0 to 1), item, place, moment}]
        self.record = self.error = self.at = None
        self._random = np.random.default_rng(self.numbers["seed"])
        self._work, self._seen = self.cell.run(), None

    def _count(self, tree):
        """Photos in a part of the steps."""
        return sum(step["times"] * self._count(own) if step["kind"] == "repeat" else
                   step["kind"] == "photo" for _n, step, own in tree)

    def share(self):
        return min(len(self.photos) / max(self.many, 1), 1.)

    def show(self, view, t):
        view.stage({}, self.hidden)
        self.copies.show(self.owner.Document, self.cell.scene(t))

    def rest(self, view):
        """All is as in the document again."""
        self.copies.hide()
        view.stage({}, [])

    def work(self, view):
        """One photo more. view: shows a scene for a moment. Returns True at the end."""
        try:
            moment = self._work.send(self._seen)
        except StopIteration:
            self.record = self.cell.record()
            return True
        except sequence.Fault as fault:
            self.at = self.cell.now
            self.error = tr("Step {}: {}").format(self.at + 1, explain(self.owner, fault))
            return True
        self._seen = self._photo(view, *moment)
        return False

    def _photo(self, view, camera, time, item, height):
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
        gray = cellvision.gray(image, self.numbers["noise"], self._random)
        known = cellvision.known(gray, found, height, self.cell.items[item].size,
                                 self.cell.items[item].form)
        last, _new, lost = cellvision.work(known, vision(owner, camera, self.s))[-1]
        seen = None if lost else last.get("found")
        small = image.scaledToWidth(640, QtCore.Qt.SmoothTransformation)
        moment = camera, time, item, height
        self.photos.append({
            "camera": camera, "time": time, "item": item, "image": small, "moment": moment,
            "corners": None if seen is None else last.get("drawn", last.get("corners")) / found["size"],
            "dots": "drawn" in last, "cross": None if seen is None else cellvision._cross(
                known, seen) / found["size"], "place": seen})
        if seen is None:
            self.lost = moment, cellvision.why(lost)
        return seen

    # --- what there is to show ---------------------------------------------------------------
    def eye(self, camera, _time):
        """A camera as it was for a photo."""
        return self.cameras[camera]

    def shown(self):
        """The cameras whose photos are shown."""
        return list(self.cameras)

    def title(self, camera, _photo):
        return label(self.owner, camera)

    def log(self, folder):
        return write_log(self, folder)

    def photo(self, camera, time):
        """The last photo of a camera at a time, or None."""
        found = [p for p in self.photos if p["camera"] == camera and p["time"] <= time + 1e-9]
        return max(found, key=lambda p: p["time"]) if found else None

    def lights(self, time):
        """{light: whether it is interrupted}"""
        cell, out = self.cell, {}
        for name, light in self.s["lights"].items():
            belt, out[name] = self.s["belts"][light["belt"]], False
            for i, item in enumerate(cell.items):
                x, y, z = (self.back[light["belt"]] @ cell.pose(i, time)[:, 3])[:3]
                if abs(z) < 20 and abs(y) < belt["wide"] / 2 and abs(x - light["x"]) < 2000:
                    angle = sequence.spot(self.back[light["belt"]] @ cell.pose(i, time))[2]
                    out[name] |= -item.ahead(angle) < x - light["x"] < item.ahead(angle + math.pi)
        return out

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
        for key in self.s["things"]:
            obj = self.owner.Document.getObject(key)
            bare, place = robotclash._bare(cellplan.world(obj))
            bodies[key] = robotclash._body([(robotclash._key(obj, bare), bare, place)])
            base[key] = np.linalg.inv(self.s["frames"][key])
        everything = [*scene.bodies[:scene.count], *around, *bodies.values()]
        first, one = scene.count + len(around), np.eye(4)
        still = range(scene.count, first)
        pairs, hits = clash.Pairs(everything), {}
        names += [label(self.owner, key) for key in bodies]
        last, times = scene.count - 1, np.arange(0, cell.end, gap)
        for number, t in enumerate(times):
            links = scene.poses(cell.arm.at(t))[:, 0]
            now, k = cell.scene(t), (cell.held(t) or (None,))[0]
            watch = [(i, n, links[i], one) for i in range(1, scene.count) for n in still]
            watch += [(i, j, links[i], links[j]) for i, j in scene.own]
            for n, key in enumerate(bodies, first):
                for which, place in now[key].items():
                    at, held = place @ base[key], which == k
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


def explain(owner, fault):
    reason, name = fault.args
    text = {
        **FAULTS,
        "lost": N("{} does not find the thing in the picture."),
        "nothing": N("Nothing lies in the picture of {}."),
        "view": N("The robot finds no place beside the picture of {}. Move the camera away, or make "
                  "its angle smaller."),
        "reach": N("The robot does not reach this place, or not deep enough."),
        "high": N("The stack is too high for this robot: it does not get over {} parts on top of each "
                  "other. Stack fewer, or give the robot more stroke or reach at “Set Up…”."),
        "empty": N("Nothing comes on {} any more that could reach the light barrier."),
        "unseen": N("{} has found nothing new since the last part was taken. Put a photo before."),
        "full": N("There is a part in the gripper already."),
        "none": N("There is nothing in the gripper."),
        "bare": N("Nothing lies there that the robot could take."),
        "hold": N("The gripper finds no place to hold “{}”: no even surface is large enough, and it is "
                  "too thick to fit between the fingers. At “Set Up…” of the robot, you can change the "
                  "room between the fingers."),
        "long": N("The sequence is too long."),
    }[reason]
    return tr(text).format(label(owner, name) if isinstance(name, str) else "" if name is None else name)


def event_text(owner, event):
    _time, what, name = event
    return tr(TEXTS[what]).format(label(owner, name))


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
    owner = run.owner
    three = lambda found: [float(found[0]), float(found[1]), math.degrees(found[2])]  # noqa: E731
    names = [a["name"] for a in robot.data(owner)["axes"]]
    rows = []
    for r in run.cell.rows:
        rows.append([r["part"] + 1, label(owner, r["thing"]), label(owner, r["on"]) if r["on"] else "",
                     r["level"] + 1, None if r["photo"] is None else float(r["photo"]),
                     *three(r["seen"]), *three(r["grip"]), *three(r["place"]), *three(r["off"]),
                     r["cycle"], r["fastest"], r["mean"], names[r["axis"]], 100 * r["share"]])
    spots = [" X [mm]", " Y [mm]", " " + tr("angle") + " [°]"]
    _table(os.path.join(folder, tr("Parts") + ".csv"), [
        tr("Part"), tr("What"), tr("Put on"), tr("Layer"), tr("Photo") + " [s]",
        *(tr("Seen") + e for e in spots), *(tr("Correction pick") + e for e in spots),
        *(tr("Correction place") + e for e in spots), *(tr("Offset") + e for e in spots),
        tr("Cycle") + " [s]", tr("Tool, highest") + " [mm/s]", tr("Tool, mean") + " [mm/s]",
        tr("Fastest axis"), tr("of its limit") + " [%]"], rows)
    rec = run.record
    turn = robot.chain(owner).turn
    axes = np.where(turn, np.degrees(rec["axes"]), rec["axes"])
    rates = np.where(turn, np.degrees(rec["rates"]), rec["rates"])
    _table(os.path.join(folder, tr("Speeds") + ".csv"), [
        tr("Time") + " [s]", tr("Tool") + " [mm/s]",
        *(f"{n} [{'°' if t else 'mm'}]" for n, t in zip(names, turn)),
        *(f"{n} [{'°' if t else 'mm'}/s]" for n, t in zip(names, turn)),
        *(label(owner, n) + " [mm/s]" for n in rec["belts"])],
        ([float(x) for x in (t, v, *a, *r, *b)] for t, v, a, r, *b in zip(
            rec["times"], rec["speed"], axes, rates, *rec["belts"].values())))
    _table(os.path.join(folder, tr("Events") + ".csv"), [tr("Time") + " [s]", tr("Event")],
           ([e[0], event_text(owner, e)] for e in run.cell.events))
    return folder


def summary(run):
    """(largest offset in mm, in degrees, mean time for a part)"""
    rows = run.cell.rows
    cycles = [r["cycle"] for r in rows if r["cycle"]]
    return (max((math.hypot(*r["off"][:2]) for r in rows), default=0.),
            max((abs(math.degrees(r["off"][2])) for r in rows), default=0.),
            sum(cycles) / len(cycles) if cycles else None)
