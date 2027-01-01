# SPDX-License-Identifier: LGPL-2.1-or-later
"""The surroundings of a robot, measured as they stand in the document: belts and what comes on
them, light barriers, cameras, and things that lie about. What does not fit is said for each."""
import json
import math

import FreeCAD as App

from . import cellparts, celltable, robot, robotcamera, robotclash
from .catalog import N, tr
from .solver import forms, sequence

V = App.Vector
CELL = "FeatureFlowCell"
PIXELS = (2448, 2048)
LENS = 790.  # mm between a belt and the lens over it, at least
# What a belt does, beside what comes on it: name, title, unit, usual (for carriers), limits
BELT = [
    ("speed", N("Speed"), "mm/s", 400., 500., 20., 2000.),
    ("gap", N("Room between the things"), "mm", 180., 160., 5., 5000.),
    ("scatter", N("Things lie off the middle by up to"), "mm", 20., .3, 0., 500.),
    ("turn", N("Things lie turned by up to"), "°", 180., .1, 0., 180.),
]


def data(owner):
    """What is kept of the sequence, or None for a robot without one."""
    text = getattr(owner, CELL, "") if owner is not None else ""
    if not text:
        return None
    info = json.loads(text)
    return info if "steps" in info else older(owner, info)


def store(owner, info):
    if CELL not in owner.PropertiesList:
        owner.addProperty("App::PropertyString", CELL, "FeatureFlow")
        owner.setEditorMode(CELL, 2)
    setattr(owner, CELL, json.dumps(info, sort_keys=True))


def older(owner, info):
    """The sequence of a stacking cell from the versions 0.23 to 0.25, as steps."""
    roles, n = dict(info.get("roles", {})), info.get("numbers", {})
    for key, name in (("part", "parts"), ("carrier", "carriers")):
        if not roles.get(key) and info.get(name):
            roles[key] = info[name][0]
    doc, belts = owner.Document, {}
    for key, thing, usual in (("belt_in", "part", ("in", "scatter", "turn", 20., 180.)),
                              ("belt_out", "carrier", ("out", "play", "play_turn", .3, .1))):
        if doc.getObject(roles.get(key) or "") is not None:
            way, off, turn, much, far = usual
            belts[roles[key]] = {
                "thing": roles.get(thing), "speed": n.get("speed_" + way, 400.),
                "scatter": n.get(off, much), "turn": n.get(turn, far), "pin": key == "belt_out"}
            back = info.get("back", {}).get(key)
            if back is not None:
                belts[roles[key]]["back"] = back
    steps = []
    if all(doc.getObject(roles.get(k) or "") is not None for k in (
            "belt_in", "light_in", "camera_in", "belt_out", "light_out", "camera_out")):
        steps = [
            {"kind": "belt", "belt": roles["belt_out"], "until": roles["light_out"]},
            {"kind": "repeat", "times": int(n.get("stack", 2))},
            {"kind": "belt", "belt": roles["belt_in"], "until": roles["light_in"]},
            {"kind": "photo", "camera": roles["camera_in"]},
            {"kind": "pick", "at": roles["camera_in"]},
            {"kind": "photo", "camera": roles["camera_out"]},
            {"kind": "place", "at": roles["camera_out"]}, {"kind": "end"}]
    seen = info.get("vision") or [None, None]
    return {"steps": steps, "belts": belts, "base": info.get("base", []),
            "hide": [*info.get("parts", ()), *info.get("carriers", ())],
            "numbers": {k: n[k] for k in ("ptp", "lin", "slip", "repeat", "noise", "seed") if k in n},
            "vision": {roles[k]: v for k, v in zip(("camera_in", "camera_out"), seen)
                       if v and roles.get(k)}}


# --- shapes and places ------------------------------------------------------------------------------

def world(obj):
    """The object's shape where it stands in the document."""
    import Part

    shape = Part.getShape(obj)
    outer = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
    if not outer.isIdentity():
        shape = Part.Shape(shape)
        shape.Placement = outer.multiply(shape.Placement)
    return shape


_lying = {}


def _lay(obj):
    """(sizes, its frame in the part, its form, the part's place, whether it lies flat)"""
    import numpy as np

    bare, place = robotclash._bare(world(obj))
    turn = robot._matrix(place)[:3, :3]
    up = turn[2]  # the document's Z, seen from the part
    axis = int(np.abs(up).argmax())
    way = np.zeros(3)
    way[axis] = math.copysign(1, up[axis])
    key = robotclash._key(obj, bare), axis, way[axis]
    if key not in _lying:
        points, triangles = bare.tessellate(.1)
        points = np.array([tuple(p) for p in points])
        one = np.eye(3)[(axis + 1) % 3]
        basis = np.column_stack([one, np.cross(way, one), way])
        low, high = (points @ basis).min(0), (points @ basis).max(0)
        if high[1] - low[1] > high[0] - low[0] + 1e-6:
            basis = np.column_stack([basis[:, 1], -basis[:, 0], way])
            low, high = (points @ basis).min(0), (points @ basis).max(0)
        if len(_lying) > 100:
            _lying.clear()
        frame = np.eye(4)
        frame[:3, :3] = basis
        frame[:3, 3] = basis @ [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]
        form = forms.Form((points - frame[:3, 3]) @ basis, triangles)
        if form.turns > 2 and form.turns % 2:  # a triangle turns about its center of mass
            frame[:3, 3] += basis[:, :2] @ form.middle
            form = forms.Form(form.points - [*form.middle, 0], form.triangles)
        _lying[key] = tuple(float(x) for x in high - low), frame, form
    return (*_lying[key], robot._matrix(place), float(up @ way) > math.cos(math.radians(.5)))


def lying(obj):
    """(length, width, height, its frame in the document, whether it lies flat) of a part.

    The frame: the middle of the lower side, X along the longer side, Z up.
    """
    sizes, frame, _form, place, flat = _lay(obj)
    return (*sizes, place @ frame, flat)


def form_of(obj):
    """The form of a part as it lies, see solver/forms.py."""
    return _lay(obj)[2]




def belt_frame(obj, back):
    """(frame of the belt's surface with X the way it runs, sizes, whether it is level)."""
    import numpy as np

    sizes = cellparts.sizes(obj)
    frame = robot._matrix(obj.getGlobalPlacement()) @ sequence.flat(
        0, 0, sizes["height"], math.pi if back else 0.)
    return frame, sizes, bool(frame[2, 2] > math.cos(math.radians(.1)) and np.isfinite(frame).all())


def on_belt(frame, point):
    """A place in the document in the numbers of a belt: along, across, above."""
    import numpy as np

    return (np.linalg.inv(frame) @ [*point, 1.])[:3]


# --- what there is -------------------------------------------------------------------------------------

def standard(doc, kind):
    return [o for o in doc.Objects if (cellparts.data(o) or {}).get("kind") == kind]


def pieces(doc):
    """Standard parts that are carried."""
    return [o for kind in ("part", "bush", "carrier") for o in standard(doc, kind)]


def links_of(doc):
    """Names of all objects that robots consist of."""
    return {n for o in robot.robots(doc) for names in robot.data(o)["links"] for n in names}


def anything(doc):
    """Whether there is more than a robot: belts, sensors, cameras or things to carry."""
    return any(cellparts.PART in o.PropertiesList for o in doc.Objects)


def things(owner):
    """Objects that can lie on a belt: workpieces, carriers and parts of one's own."""
    doc, info = owner.Document, data(owner) or {}
    robots = {o.Name for o in robot.robots(doc)}
    other = {o.Name for o in doc.Objects if cellparts.data(o)} | {*info.get("base", ())} | (
        links_of(doc)) | robots
    return pieces(doc) + [o for o, _shape in robot.loose_parts(owner) if o.Name not in other
                          and not any(n.Name in robots for n in o.InList + o.OutList)]


def over(belt, point):
    """Whether a place is over a belt."""
    frame, sizes, _level = belt_frame(belt, False)
    x, y, _z = on_belt(frame, point)
    return max(abs(x) / sizes["length"], abs(y) / sizes["width"]) < .5


def lights_of(belt):
    return [o for o in standard(belt.Document, "light") if over(belt, o.getGlobalPlacement().Base)]


def _lies_on(belt, obj):
    *_size, place, _flat = lying(obj)
    frame, _sizes, _level = belt_frame(belt, False)
    return over(belt, place[:3, 3]) and abs(on_belt(frame, place[:3, 3])[2]) < 3


def belt_data(owner, belt):
    """{thing (an object or None), back, pin, speed, gap, scatter, turn} as chosen, else usual."""
    kept = (data(owner) or {}).get("belts", {}).get(belt.Name, {})
    if "thing" in kept:
        thing = owner.Document.getObject(kept["thing"] or "")
    else:
        thing = next((o for o in things(owner) if _lies_on(belt, o)), None)
    tray = (cellparts.data(thing) or {}).get("kind") == "carrier" if thing else False
    pin = kept.get("pin", tray)
    out = {key: kept.get(key, heavy if pin else usual)
           for key, _title, _unit, usual, heavy, _low, _high in BELT}
    back = kept.get("back")
    if back is None:  # so that things come to the light
        frame, sizes, _level = belt_frame(belt, False)
        ways = [on_belt(frame, o.getGlobalPlacement().Base)[0] for o in lights_of(belt)]
        back = bool(ways) and max(ways) < -.1 * sizes["length"]
    return dict(out, thing=thing, back=bool(back), pin=pin)


def set_belt(owner, belt, title=None, **new):
    """What is chosen for a belt; a thing is an object or None."""
    info = data(owner) or {"steps": []}
    if "thing" in new:
        new["thing"] = new["thing"].Name if new["thing"] is not None else None
    belts = dict(info.get("belts", {}))
    belts[belt.Name] = dict(belts.get(belt.Name, {}), **new)
    robot.undoable(owner, title or belt.Label, lambda: store(owner, dict(info, belts=belts)))


def mark(owner):
    """Changes as soon as anything does that matters for a run."""
    doc = owner.Document
    parts = [(o.Name, o.Label, str(o.Placement), getattr(o, cellparts.PART, ""))
             for o in doc.Objects if cellparts.PART in o.PropertiesList]
    for belt in standard(doc, "belt"):
        obj = belt_data(owner, belt)["thing"]
        if obj is not None and not cellparts.data(obj):
            bare, place = robotclash._bare(world(obj))
            parts.append((belt.Name, obj.Label, robotclash._key(obj, bare), str(place)))
    return (doc.Name, owner.Name, getattr(owner, CELL, ""), getattr(owner, robot.DATA),
            str(owner.getGlobalPlacement()), tuple(parts), getattr(owner, robotcamera.CAMERA, ""),
            tuple((o.Name, getattr(o, CELL, ""), str(o.getGlobalPlacement()), getattr(o, robot.DATA))
                  for o in robot.robots(doc) if o != owner))


# --- measuring ----------------------------------------------------------------------------------------

def lens(obj):
    """(where a camera on a stand is, looking along its Z; its angle)."""
    sizes = cellparts.sizes(obj)
    return obj.getGlobalPlacement().multiply(App.Placement(
        V(0, 0, sizes["height"]), App.Rotation(V(1, 0, 0), 180))), sizes["angle"]


def gripper(owner):
    """(room between the fingers, how far they reach out of the gripper) in mm."""
    sizes = robot.data(owner)["sizes"]
    long, room = sizes.get("grip", 100.), sizes.get("open", 25.)
    return float(room), float(max(.65 * long - 15, 0.))


def measure(owner):
    """({belts, lights, cameras, tables, things, frames, still}, {object's name: what is wrong})"""
    import numpy as np

    doc, wrong = owner.Document, {}
    s = {"belts": {}, "lights": {}, "cameras": {}, "things": {}, "frames": {}, "still": [],
         "forms": {}, "grips": {}, "tables": {}}
    hand = gripper(owner)

    def thing(obj):
        *size, place, flat = lying(obj)
        s["things"][obj.Name], s["frames"][obj.Name] = tuple(size), place
        form = s["forms"][obj.Name] = form_of(obj)
        if hand not in form.grips:
            form.grips[hand] = form.grip(*hand)
        s["grips"][obj.Name] = form.grips[hand]
        if not flat:
            wrong[obj.Name] = tr("It does not lie flat.")
        return place

    belts = standard(doc, "belt")
    for belt in belts:
        own = belt_data(owner, belt)
        frame, sizes, level = belt_frame(belt, own["back"])
        if not level:
            wrong[belt.Name] = tr("The belt is not level.")
        found = {"frame": frame, "span": sizes["length"], "wide": sizes["width"], "first": None,
                 "angle": 0., "pin": own["pin"], **{k: own[k] for k in ("speed", "gap", "scatter")},
                 "turn": math.radians(own["turn"]), "thing": None}
        if own["thing"] is not None:
            place = thing(own["thing"])
            x, y, angle = sequence.spot(np.linalg.inv(frame) @ place)
            found["thing"] = own["thing"].Name
            if s["forms"][found["thing"]].turns == 2:
                found["angle"] = math.pi / 2 if abs(math.sin(angle)) > .75 else 0.
            else:  # it matters which way it points
                found["angle"] = round(angle / (math.pi / 2)) * math.pi / 2
            if not lights_of(belt) and abs(x) < sizes["length"] / 2:
                found["first"] = x, y, angle
            long, wide, _high = s["things"][own["thing"].Name]
            loose = own["turn"] > 12 and not own["pin"]
            need = math.hypot(long, wide) if loose else (
                long if abs(math.sin(found["angle"])) > .5 else wide)
            if need + 2 * own["scatter"] > sizes["width"] + 1:
                wrong[belt.Name] = tr("Too narrow: things that lie like that need {} mm.").format(
                    f"{need + 2 * own['scatter']:.0f}")
        s["belts"][belt.Name] = found
    for light in standard(doc, "light"):
        place = light.getGlobalPlacement()
        belt = next((b for b in belts if over(b, place.Base)), None)
        if belt is None:
            wrong[light.Name] = tr("It does not stand across a belt.")
            continue
        frame = s["belts"][belt.Name]["frame"]
        way = frame[:3, :3].T @ tuple(place.Rotation.multVec(V(0, 1, 0)))
        high = on_belt(frame, place.multVec(V(0, 0, cellparts.beam(light))))[2]
        if abs(way[1]) < .94:
            wrong[light.Name] = tr("It does not stand across a belt.")
        elif not 0 < high < 40:
            wrong[light.Name] = tr("Its light does not pass just above the belt: {} mm.").format(
                f"{high:.0f}")
        s["lights"][light.Name] = {"belt": belt.Name, "x": float(on_belt(frame, place.Base)[0])}
    used = {b["thing"] for b in s["belts"].values()} | {*(data(owner) or {}).get("hide", ())}
    for obj in pieces(doc):  # what lies beside the belts
        if obj.Name not in used:
            place = lying(obj)[3]
            if not any(over(b, place[:3, 3]) for b in belts):
                thing(obj)
                s["still"].append((obj.Name, place))
    s["still"].sort(key=lambda e: e[1][2, 3])
    for table in standard(doc, "table"):
        s["tables"][table.Name] = found = celltable.data(table)
        if celltable.pitches(cellparts.sizes(table)) is None:
            wrong[table.Name] = tr("With its feed it would stop between two places.")
        elif found["frame"][2, 2] < math.cos(math.radians(.1)):
            wrong[table.Name] = tr("It is not level.")
    for camera in standard(doc, "camera"):
        s["cameras"][camera.Name] = _camera(camera, s)
    return s, wrong


def _camera(obj, s):
    """What a camera sees, and which belts are in its picture."""
    import numpy as np

    eye, angle = lens(obj)
    found = {"eye": eye, "size": PIXELS, "angle": angle}
    under = [f for f in s["belts"].values() if abs((np.linalg.inv(f["frame"]) @ [
        *eye.Base, 1.])[1]) < f["wide"] / 2 and abs((np.linalg.inv(f["frame"]) @ [
            *eye.Base, 1.])[0]) < f["span"] / 2]
    floor = under[0]["frame"][2, 3] + (
        s["things"][under[0]["thing"]][2] if under[0]["thing"] else 0) if under else (
            obj.getGlobalPlacement().Base.z)
    found["distance"] = float(eye.Base.z - floor)

    def sees(point):
        pixels = in_picture(found, np.array([point[:2]], float), float(point[2]))
        return pixels is not None and bool(((pixels > 0) & (pixels < PIXELS)).all())

    found["sees"] = sees
    found["belts"] = [n for n, b in s["belts"].items() if any(
        sees((b["frame"] @ [x, y, 0, 1])[:3])
        for x in np.linspace(-b["span"] / 2, b["span"] / 2, max(int(b["span"] / 40), 3))
        for y in (-b["wide"] / 2, 0, b["wide"] / 2))]
    frame = under[0]["frame"] if under else np.eye(4)
    turn = math.atan2(frame[1, 0], frame[0, 0]) + (under[0]["angle"] if under else 0.)
    found["spot"] = np.array([eye.Base.x, eye.Base.y, turn])
    return found


def on_plane(camera, pixels, height):
    """Places in the document of points in a picture that lie at a height."""
    import numpy as np

    f, (wide, high) = robotcamera.focal(camera), camera["size"]
    pose = robot._matrix(camera["eye"])
    ways = np.column_stack([(pixels[:, 0] - wide / 2) / f, (pixels[:, 1] - high / 2) / f,
                            np.ones(len(pixels))]) @ pose[:3, :3].T
    return pose[:3, 3] + ways * ((height - pose[2, 3]) / ways[:, 2])[:, None]


def in_picture(camera, points, height):
    """Pixels of places in the document, or None if some are behind the camera. height: of all, or
    one for each."""
    import numpy as np

    f, (wide, high) = robotcamera.focal(camera), camera["size"]
    seen = np.column_stack([points, np.full(len(points), height), np.ones(len(points))]) @ (
        np.linalg.inv(robot._matrix(camera["eye"])).T)
    if (seen[:, 2] < 1).any():
        return None
    return seen[:, :2] / seen[:, 2:3] * f + [wide / 2, high / 2]


_clouds = {}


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


def links(owner):
    """Points on each link, seen from the robot's foot with all axes at zero."""
    import Part
    import numpy as np

    info, doc = robot.data(owner), owner.Document
    key = doc.Name, owner.Name, getattr(owner, robot.DATA)
    if key not in _clouds:
        out = []
        for names in info["links"]:
            clouds = []
            for name in names:
                obj = doc.getObject(name)
                shape = Part.Shape(Part.getShape(obj))
                shape.Placement = robot._placement(info["zero"][name]).multiply(
                    obj.Placement.inverse()).multiply(shape.Placement)
                if shape.Faces:
                    clouds.append(_cloud(shape))
            out.append(np.concatenate(clouds) if clouds else np.zeros((0, 3)))
        if len(_clouds) > 5:
            _clouds.clear()
        _clouds[key] = out
    return _clouds[key]


class Sight:
    """Tells whether the robot, or the part in its gripper, is in a camera's picture."""

    MARGIN = 40  # pixels

    def __init__(self, owner, s):
        import numpy as np

        self.chain, self.foot = robot.chain(owner), robot._matrix(owner.getGlobalPlacement())
        self.clouds, self.cameras = links(owner), s["cameras"]
        self.things, self.round, turns = {}, {}, np.linspace(0, 2 * math.pi, 24, endpoint=False)
        for name, (a, b, c) in s["things"].items():
            self.things[name] = np.array([(x, y, z) for x in np.linspace(-a / 2, a / 2, 9)
                                          for y in np.linspace(-b / 2, b / 2, 6) for z in (0, c)])
            r = math.hypot(a, b) / 2  # however it is turned
            self.round[name] = np.array([(r * math.cos(t), r * math.sin(t), z)
                                         for t in turns for z in (0, c)])
        self.back = {n: np.linalg.inv(robot._matrix(c["eye"])) for n, c in self.cameras.items()}

    def clear(self, camera, axes, thing=None, held=None, turning=False):
        links_ = self.chain.links(axes)
        found, back = self.cameras[camera], self.back[camera] @ self.foot
        f, (wide, high) = robotcamera.focal(found), found["size"]
        clouds = list(zip(links_, self.clouds))[1:]  # the foot stands still, beside the pictures
        if thing is not None:
            clouds.append((links_[-1] @ self.chain.tool @ held, (self.round if turning else self.things)[thing]))
        for link, cloud in clouds:
            move = back @ link
            p = cloud @ move[:3, :3].T + move[:3, 3]
            p = p[p[:, 2] > 1]
            if ((abs(p[:, 0]) * f < p[:, 2] * (wide / 2 + self.MARGIN))
                    & (abs(p[:, 1]) * f < p[:, 2] * (high / 2 + self.MARGIN))).any():
                return False
        return True


def ways_to(owner, place, yaw, heights):
    """Axes that bring the tool over a place at the first height, if it can go down to all others
    from there. There may be several ways to hold the arm."""
    import numpy as np

    arm, foot = robot.chain(owner), robot._matrix(owner.getGlobalPlacement())
    back, home = np.linalg.inv(foot), robot.inner(owner, robot.data(owner)["home"])

    def goal(z):
        return back @ sequence.flat(*place, z, yaw) @ np.diag([1., -1., -1., 1.])

    aim = goal(heights[0])[:3, 3]
    starts = []
    for elbow in (1, -1):
        q = np.array(home, float)
        if elbow < 0:
            if arm.count < 2 or not arm.turn[1]:
                continue
            q[1] = -q[1]
        elif arm.turn[0]:
            tip = arm.tip(q)[:3, 3]
            way = arm.way[0] @ [0, 0, 1]
            turn = math.atan2(aim[1], aim[0]) - math.atan2(tip[1], tip[0])
            q[0] += math.copysign(1, way) * ((turn + math.pi) % (2 * math.pi) - math.pi)
        starts.append(np.clip(q, arm.low, arm.high))
    random, out = np.random.default_rng(2), []
    starts += [random.uniform(np.maximum(arm.low, -3), np.where(
        arm.turn, np.minimum(arm.high, 3), arm.high)) for _n in range(8)]
    for number, start in enumerate(starts):
        if number > 1 and out:
            break
        for half in (0., math.pi):
            found = sequence.spun(arm, goal(heights[0]) @ sequence.flat(0, 0, 0, half), start)
            if not found:
                continue
            q = now = min(found, key=lambda a: abs(a[-1]))
            for z in heights[1:]:
                want = arm.tip(q).copy()
                want[2, 3] = goal(z)[2, 3]
                now, miss = arm.solve(want, now)
                if now is None or miss > sequence.TILT:
                    break
            else:
                if not any(np.abs(q[:-1] - o[:-1]).max() < .01 for o in out):
                    out.append(q)
                break
    return out


class Help:
    """What the sequence asks about the robot."""

    def __init__(self, owner, s):
        self.owner, self.sight = owner, Sight(owner, s)
        self.clear = self.sight.clear

    def inner(self, joints):
        return robot.inner(self.owner, joints)

    def ways(self, place, angle, heights):
        return ways_to(self.owner, place, angle, heights)

    def aside(self, poses, high, thing):
        """Axes beside all pictures, near the ways of the robot, or None."""
        import numpy as np

        owner, sight = self.owner, self.sight
        arm, foot = robot.chain(owner), robot._matrix(owner.getGlobalPlacement())
        back = np.linalg.inv(foot)
        tips = [(foot @ arm.tip(q))[:3, 3] - foot[:3, 3] for q in poses]
        reach = max(np.hypot(*t[:2]) for t in tips)
        held = np.diag([1., -1., -1., 1.])
        if thing is not None:
            held[2, 3] = sight.things[thing][:, 2].max()
        for up in (0., 120., 250.):
            found = []
            for share in np.arange(.3, 1.35, .1):
                for angle in np.radians(np.arange(-180, 180, 12.)):
                    at = foot[:2, 3] + share * reach * np.array([math.cos(angle), math.sin(angle)])
                    goal = back @ sequence.flat(*at, high + up, 0) @ np.diag([1., -1, -1, 1])
                    far = [np.hypot(*(at - foot[:2, 3] - t[:2])) for t in tips]
                    found.append((max(far), goal, poses[int(np.argmin(far))]))
            found.sort(key=lambda f: f[0])
            best = None
            for far, goal, start in found:
                if best is not None and far > best[2]:
                    break
                q, miss = arm.solve(goal, start, 30)
                if q is None or arm.count > 4 and miss > .05:
                    continue
                q[-1] = start[-1]
                cost = max(np.abs(q - p)[:-1].max() for p in poses) if arm.count > 4 else max(
                    np.abs(q - p)[:2].max() for p in poses)
                if (best is None or cost < best[0]) and all(
                        sight.clear(c, q, thing, held, True) for c in sight.cameras):
                    best = cost, q, far + .25 * reach
            if best is not None:
                return best[1]
        return None


# --- where something new belongs -----------------------------------------------------------------------

def _upright(x, y, z, yaw):
    return App.Placement(V(x, y, z), App.Rotation(V(0, 0, 1), math.degrees(yaw)))


def _in_front(owner, doc):
    """(x, y, z, angle) before the robot, where no belt is yet: left, right, then further on."""
    belts = standard(doc, "belt")
    if owner is None:
        return 0., 600. * len(belts), 0., 0., 600.
    foot = robot._matrix(owner.getGlobalPlacement())
    reach = _reach(robot.chain(owner))
    spots = [(foot @ [.52 * reach, side * reach, 0, 1])[:3] for side in (.5, -.5, 0., 1.2, -1.2)]
    free = [p for p in spots if not any(over(b, p) for b in belts)]
    return (*(free or spots)[0], math.atan2(foot[1, 0], foot[0, 0]), reach)


def fitting(owner, kind, doc, belt=None):
    """(sizes, place) for a new standard part, so that it suits the robot and what is there."""
    import numpy as np

    sizes, belts = cellparts.usual(kind), standard(doc, "belt")
    if kind == "table":
        return _fitting_table(owner, doc, sizes)
    if kind == "belt":
        x, y, z, yaw, reach = _in_front(owner, doc)
        if belts:
            sizes["height"] = float(belt_frame(belts[0], False)[0][2, 3]) - z
        elif owner is not None:
            # As low as the robot reaches with room above; less room if it has none.
            sizes["height"] = next((high for room in (130, 100, 75) for high in (
                60., 100., 150., 200., 300., 400., 500., 600., 750.) if ways_to(
                    owner, (x, y), yaw, [z + high + room, z + high + 10])), 60.)
        sizes["length"], sizes["width"] = 1800., 320.
        return sizes, _upright(x, y, z, yaw)
    if kind == "cover" and belts:
        belt = belt or belts[-1]
        frame, size, _level = belt_frame(belt, False)
        sizes["width"], sizes["height"] = size["width"], size["height"] + 75.
        x, y, _z = (frame @ [(sizes["length"] - size["length"]) / 2, 0, 0, 1])[:3]
        return sizes, _upright(x, y, frame[2, 3] - size["height"], math.atan2(
            frame[1, 0], frame[0, 0]))

    def lacks(b):  # a belt that has none of these yet
        if kind == "light":
            return not lights_of(b)
        if kind == "camera":
            return not any(over(b, o.getGlobalPlacement().Base) for o in standard(doc, "camera"))
        return not any(_lies_on(b, o) for o in pieces(doc))

    free = [b for b in belts if lacks(b)]
    belt = belt or (free or belts or [None])[-1 if kind == "carrier" else 0]
    if belt is None:
        x, y, z, yaw, _reach_ = _in_front(owner, doc)
        return sizes, _upright(x, y, z, yaw)
    back = belt_data(owner, belt)["back"] if owner is not None else False
    frame, size, _level = belt_frame(belt, back)
    yaw, floor = math.atan2(frame[1, 0], frame[0, 0]), frame[2, 3] - size["height"]
    here = [o for o in pieces(doc) if _lies_on(belt, o)]
    own = belt_data(owner, belt) if owner is not None else None
    if own is not None and own["thing"] is not None:
        here = [own["thing"], *here]
    long, wide, tall = lying(here[0])[:3] if here else (230., 110., 15.)
    tray = bool(here) and (cellparts.data(here[0]) or {}).get("kind") == "carrier"
    half = (min(long, wide) + math.hypot(long, wide)) / 4 if not tray else long / 2
    limit = size["length"] / 2 - math.hypot(long, wide) / 2 - 40
    if here and over(belt, lying(here[0])[3][:3, 3]):
        stop = float(on_belt(frame, lying(here[0])[3][:3, 3])[0])
    elif owner is not None:  # where the robot reaches well
        foot = robot._matrix(owner.getGlobalPlacement())
        x, y, _z = on_belt(frame, foot[:3, 3])
        ahead = math.sqrt(max((.74 * _reach(robot.chain(owner))) ** 2 - y * y, 0))
        front = (foot @ [1, 0, 0, 0])[:3] @ frame[:3, 0]
        stop = x + math.copysign(ahead, front if abs(front) > .2 else -x)
    else:
        stop = 0.
    stop = float(np.clip(stop, -max(limit, 0), max(limit, 0)))
    if kind == "light":
        speed = own["speed"] if own else 400.
        x, y, _z = (frame @ [stop + half - sequence.brake(speed), 0, 0, 1])[:3]
        return dict(sizes, width=size["width"], height=size["height"]), _upright(x, y, floor, yaw)
    x, y, top = (frame @ [stop, 0, 0, 1])[:3]
    if kind == "camera":
        side = 1  # the mast is away from the robot
        need = 0.
        if owner is not None:
            foot, arm = robot._matrix(owner.getGlobalPlacement()), robot.chain(owner)
            side = 1 if on_belt(frame, foot[:3, 3])[1] < 0 else -1
            # Above the arm: its highest point while it picks up something there.
            for q in ways_to(owner, (x, y), yaw, [top + tall + 120, top + tall + 10]):
                high = max(float((cloud @ (foot @ link)[:3, :3].T + (foot @ link)[:3, 3])[
                    :, 2].max()) for cloud, link in list(zip(links(owner), arm.links(q)))[1:]
                    if len(cloud))
                need = min(need or high, high)
        height = max(LENS, need + 130 - top)
        scatter = own["scatter"] if own else 20.
        across = 2 * (scatter + 20) + math.hypot(long, wide)
        angle = 2 * math.degrees(math.atan(
            across * PIXELS[0] / PIXELS[1] / 2 / (height - tall)))
        return dict(sizes, width=max(590., size["width"] + 190), height=float(
            top + height - floor), angle=math.ceil(angle * 10) / 10), _upright(
                x, y, floor, yaw + (0 if side > 0 else math.pi))
    return sizes, _upright(x, y, top, yaw)


def _fitting_table(owner, doc, sizes):
    """Its first stop is well in reach, on the free side of the robot."""
    if owner is None:
        return sizes, App.Placement(V(600. * len(standard(doc, "table")), 0, 0), App.Rotation())
    x, y, z, yaw, reach = _in_front(owner, doc)
    foot = robot._matrix(owner.getGlobalPlacement())[:3, 3]
    way = V(x - foot[0], y - foot[1], 0).normalize()
    first = foot[0] + way.x * .7 * reach, foot[1] + way.y * .7 * reach
    sizes["height"] = max(50., next((high - sizes["seat"] for high in (
        160., 120., 90., 200., 260., 340., 420., 520., 640., 800.) if ways_to(
            owner, first, yaw, [z + high + 120, z + high + 10])), 120.))
    far = .7 * reach + celltable.ring(sizes)
    return sizes, App.Placement(V(foot[0] + way.x * far, foot[1] + way.y * far, z), App.Rotation(
        V(0, 0, 1), math.degrees(math.atan2(-way.y, -way.x))))


def _reach(arm):
    """How far the arm can hold its tool away from its first axis, about."""
    import numpy as np

    random, best = np.random.default_rng(3), 0.
    for _n in range(300):
        q = random.uniform(arm.low, arm.high)
        tip = arm.tip(np.where(np.abs(q) > 1e5, 0, q))[:3, 3] - arm.point[0]
        best = max(best, float(np.hypot(*tip[:2])))
    return best
