# SPDX-License-Identifier: LGPL-2.1-or-later
"""What a cell is made of: which part in the document is which belt, sensor, camera or carrier.

Everything that a run needs to know is measured on the parts as they stand: where the belts are
and which way they run, where the light crosses them, what the cameras see, how large the
workpiece and the carrier are. What is missing or does not fit is said for each of them.
"""
import json
import math

import FreeCAD as App

from . import cellparts, robot, robotcamera, robotclash
from .catalog import N, tr
from .solver import stacking

V = App.Vector
CELL = "FeatureFlowCell"
# key, kind of standard part, number of the belt, title
ROLES = [
    ("belt_in", "belt", 0, N("Belt for the parts")), ("light_in", "light", 0, N("Light Barrier 1")),
    ("camera_in", "camera", 0, N("Camera 1")), ("part", "part", 0, N("Workpiece")),
    ("belt_out", "belt", 1, N("Belt for the carriers")),
    ("light_out", "light", 1, N("Light Barrier 2")), ("camera_out", "camera", 1, N("Camera 2")),
    ("carrier", "carrier", 1, N("Carrier"))]
KIND = {key: kind for key, kind, _belt, _title in ROLES}
ON = {key: belt for key, _kind, belt, _title in ROLES}
NAMES = {key: title for key, _kind, _belt, title in ROLES}
BELTS, LIGHTS, CAMERAS = ("belt_in", "belt_out"), ("light_in", "light_out"), (
    "camera_in", "camera_out")
PIXELS = (2448, 2048)
LENS = 790.  # mm between a belt and the lens over it, at least
LIFT, GAPS = 50., (85., 60., 40., 25.)  # mm of air below the part on its way


def data(owner):
    """What is kept of the cell, or None for a robot without one."""
    text = getattr(owner, CELL, "") if owner is not None else ""
    return json.loads(text) if text else None


def store(owner, info):
    if CELL not in owner.PropertiesList:
        owner.addProperty("App::PropertyString", CELL, "FeatureFlow")
        owner.setEditorMode(CELL, 2)
    setattr(owner, CELL, json.dumps(info, sort_keys=True))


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


def lying(obj):
    """(length, width, height, its frame in the document, whether it lies flat) of a part.

    The frame: the middle of the lower side, X along the longer side, Z up.
    """
    import numpy as np

    bare, place = robotclash._bare(world(obj))
    turn = robot._matrix(place)[:3, :3]
    up = turn[2]  # the document's Z, seen from the part
    axis = int(np.abs(up).argmax())
    way = np.zeros(3)
    way[axis] = math.copysign(1, up[axis])
    key = robotclash._key(obj, bare), axis, way[axis]
    if key not in _lying:
        points = np.array([tuple(p) for p in bare.tessellate(.1)[0]])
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
        _lying[key] = tuple(float(x) for x in high - low), frame
    sizes, frame = _lying[key]
    return (*sizes, robot._matrix(place) @ frame, float(up @ way) > math.cos(math.radians(.5)))


def belt_frame(obj, back):
    """(frame of the belt's surface with X the way it runs, sizes, whether it is level)."""
    import numpy as np

    sizes = cellparts.sizes(obj)
    frame = robot._matrix(obj.getGlobalPlacement()) @ stacking.flat(
        0, 0, sizes["height"], math.pi if back else 0.)
    return frame, sizes, bool(frame[2, 2] > math.cos(math.radians(.1)) and np.isfinite(frame).all())


def on_belt(frame, point):
    """A place in the document in the numbers of a belt: along, across, above."""
    import numpy as np

    return (np.linalg.inv(frame) @ [*point, 1.])[:3]


# --- who is who -----------------------------------------------------------------------------------------

def standard(doc, kind):
    return [o for o in doc.Objects if (cellparts.data(o) or {}).get("kind") == kind]


def choices(owner, key):
    """Objects that can have a role."""
    doc, kind = owner.Document, KIND[key]
    found = standard(doc, kind)
    if key in ("part", "carrier"):
        info = data(owner) or {}
        other = {o.Name for o in doc.Objects if cellparts.data(o) and o not in found}
        other |= {*info.get("base", ()), *info.get("parts", ()), *info.get("carriers", ())}
        found += [o for o, _shape in robot.loose_parts(owner)
                  if o.Name not in other and o not in found]
    return found


def roles(owner):
    """{key: object or None}: what was chosen, else what stands where it belongs."""
    import numpy as np

    info, doc = data(owner), owner.Document
    out = {key: doc.getObject(info.get("roles", {}).get(key) or "") for key in KIND}
    for key, name in (("part", "parts"), ("carrier", "carriers")):  # cells from version 0.23
        if out[key] is None and info.get(name):
            out[key] = doc.getObject(info[name][0])
    used = {o for o in out.values() if o is not None}

    def foot(obj):
        return obj.getGlobalPlacement().Base

    def over(belt, obj):
        frame, sizes, _level = belt_frame(belt, False)
        x, y, _z = on_belt(frame, foot(obj))
        return max(abs(x) / sizes["length"], abs(y) / sizes["width"]) < .5

    belts = [b for b in standard(doc, "belt") if b not in used]
    trays = [out["carrier"]] if out["carrier"] else standard(doc, "carrier")
    if out["belt_out"] is None:
        with_tray = [b for b in belts if any(over(b, t) for t in trays)]
        if with_tray or (out["belt_in"] and belts) or len(belts) > 1:
            out["belt_out"] = with_tray[0] if with_tray else belts[-1 if not out["belt_in"] else 0]
            belts.remove(out["belt_out"])
    if out["belt_in"] is None and belts:
        out["belt_in"] = belts[0]
    for keys in (LIGHTS, CAMERAS):
        free = [o for o in standard(doc, KIND[keys[0]]) if o not in used]
        for key, belt in zip(keys, BELTS):
            if out[key] is None and out[belt] is not None:
                out[key] = next((o for o in free if over(out[belt], o)), None)
                free = [o for o in free if o is not out[key]]
    if out["carrier"] is None and trays:
        out["carrier"] = next((t for t in trays if out["belt_out"] and over(out["belt_out"], t)),
                              trays[0])
    if out["part"] is None:
        own = standard(doc, "part")
        if own:
            out["part"] = own[0]
        elif out["belt_in"] is not None:
            frame, sizes, _level = belt_frame(out["belt_in"], False)
            for obj in choices(owner, "part"):
                if obj is out["carrier"]:
                    continue
                *_size, place, _flat = lying(obj)
                x, y, z = on_belt(frame, place[:3, 3])
                if abs(z) < 3 and np.all(np.abs([x / sizes["length"], y / sizes["width"]]) < .5):
                    out["part"] = obj
                    break
    return out


def runs_back(info, found, number):
    """Whether a belt runs against its own X: as chosen, else so that it comes to the light."""
    chosen = info.get("back", {}).get(BELTS[number])
    if chosen is not None:
        return chosen
    belt, light = found[BELTS[number]], found[LIGHTS[number]]
    if belt is None or light is None:
        return False
    frame, sizes, _level = belt_frame(belt, False)
    return bool(on_belt(frame, light.getGlobalPlacement().Base)[0] < -.1 * sizes["length"])


def choose(owner, key, obj):
    info = data(owner)
    info["roles"] = {k: o.Name for k, o in roles(owner).items() if o is not None and o != obj}
    info["roles"][key] = obj.Name if obj is not None else None
    robot.undoable(owner, tr(NAMES[key]), lambda: store(owner, info))


def turn_belt(owner, number):
    info = data(owner)
    info["back"] = dict(info.get("back", {}), **{
        BELTS[number]: not runs_back(info, roles(owner), number)})
    robot.undoable(owner, tr("Turn the Belt"), lambda: store(owner, info))


def mark(owner):
    """Changes as soon as anything does that matters for the cell."""
    doc = owner.Document
    parts = [(o.Name, str(o.Placement), getattr(o, cellparts.PART, ""))
             for o in doc.Objects if cellparts.PART in o.PropertiesList]
    found = roles(owner)
    for key in ("part", "carrier"):
        obj = found[key]
        if obj is not None:
            bare, place = robotclash._bare(world(obj))
            parts.append((key, robotclash._key(obj, bare), str(place)))
    return (doc.Name, owner.Name, getattr(owner, CELL), getattr(owner, robot.DATA),
            str(owner.getGlobalPlacement()), tuple(parts),
            tuple(o.Name if o else None for o in found.values()))


# --- measuring ----------------------------------------------------------------------------------------

def lens(obj):
    """(where a camera on a stand is, looking along its Z; its angle)."""
    sizes = cellparts.sizes(obj)
    return obj.getGlobalPlacement().multiply(App.Placement(
        V(0, 0, sizes["height"]), App.Rotation(V(1, 0, 0), 180))), sizes["angle"]



def measure(owner, numbers):
    """(layout for stacking.Cell or None, {role: what is wrong}, roles). What is there is measured
    even when something is missing: the layout is only complete without any faults."""
    import numpy as np

    info, found, wrong = data(owner), roles(owner), {}
    s = dict(numbers, turn=math.radians(numbers["turn"]),
             play_turn=math.radians(numbers["play_turn"]))
    for key, _kind, belt, _title in ROLES:
        if found[key] is None:
            wrong[key] = tr("Still missing. “+” puts one where it belongs.") if (
                key in BELTS or found[BELTS[belt]] is not None) else tr("First the belt.")
    frames, belts = [None, None], [None, None]
    for number, key in enumerate(BELTS):
        if found[key] is not None:
            frames[number], belts[number], level = belt_frame(
                found[key], runs_back(info, found, number))
            if not level:
                wrong[key] = tr("The belt is not level.")
    if found["belt_in"] is not None and found["belt_in"] is found["belt_out"]:
        wrong["belt_out"] = tr("Parts and carriers need a belt each.")
    for key in ("part", "carrier"):
        if found[key] is None:
            continue
        *size, place, flat = lying(found[key])
        s[key], s[key + "_frame"] = tuple(size), place
        if not flat:
            wrong[key] = tr("It does not lie flat.")
        elif size[0] < 1.05 * size[1]:
            wrong[key] = tr("It is as long as it is wide. The camera cannot tell which way it points.")
    s["across"] = False
    if "carrier" in s and frames[1] is not None:
        way = np.linalg.inv(frames[1])[:3, :3] @ s["carrier_frame"][:3, 0]
        s["across"] = bool(abs(way[1]) > abs(way[0]))
    s["belts"], s["spans"] = frames, [b["length"] if b else None for b in belts]
    s["wides"] = [b["width"] if b else None for b in belts]
    if "part" in s:
        long, wide, _high = s["part"]
        s["size"] = math.hypot(long, wide)
        s["pitch_in"] = s["size"] + 190
    if "carrier" in s:
        s["tray"] = s["carrier"][1 if s["across"] else 0]
        s["pitch_out"] = s["tray"] + 160
    _stops(s, found, belts, frames, wrong)
    _sights(s, found, frames, wrong)
    if "part" in s and "carrier" in s and all(
            f is not None for f in frames):
        high = s["part"][2]
        tops = frames[0][2, 3] + high, frames[1][2, 3] + s["carrier"][2] + high
        s["heights"] = [tops[0]], [tops[1] + k * high for k in range(s["stack"])]
        s["highest"] = max(tops[0], s["heights"][1][-1]) + high
    return s, wrong, found


def rest(s, number):
    """How far before the light barrier the middle of a thing comes to rest."""
    if number == 0:
        return (s["size"] + min(s["part"][:2])) / 4 - stacking.brake(s["speed_in"])
    return s["tray"] / 2 - stacking.brake(s["speed_out"]) - 3


def _stops(s, found, belts, frames, wrong):
    for number, (key, what) in enumerate(zip(LIGHTS, ("part", "carrier"))):
        belt, light = belts[number], found[key]
        if belt is None or light is None:
            continue
        place = light.getGlobalPlacement()
        x, y, _z = on_belt(frames[number], place.Base)
        beam = on_belt(frames[number], place.multVec(V(0, 0, cellparts.beam(light))))
        way = frames[number][:3, :3].T @ tuple(place.Rotation.multVec(V(0, 1, 0)))
        s[key] = float(x)
        if abs(x) > belt["length"] / 2 or abs(y) > belt["width"] / 2 or abs(way[1]) < .94:
            wrong[key] = tr("It does not stand across its belt.")
        elif not 0 < beam[2] < 40:
            wrong[key] = tr("Its light does not pass just above the belt: {} mm.").format(
                f"{beam[2]:.0f}")
        elif what in s:
            stop = s["pick" if number == 0 else "place"] = float(x) - rest(s, number)
            half = s["size" if number == 0 else "tray"] / 2
            over = max(stop + half - belt["length"] / 2, -belt["length"] / 2 - stop + half)
            if over > 0:
                wrong[key] = tr("Things stop too close to the end of the belt. Move it by {} mm.")\
                    .format(f"{over:.0f}")
    if belts[0] and "part" in s and "belt_in" not in wrong:
        need = math.hypot(*s["part"][:2]) if s["turn"] > .2 else s["part"][1]
        if need + 2 * s["scatter"] > belts[0]["width"] + 1:
            wrong["belt_in"] = tr("Too narrow: parts that lie anyhow need {} mm.").format(
                f"{need + 2 * s['scatter']:.0f}")


def _sights(s, found, frames, wrong):
    import numpy as np

    s["cameras"] = [None, None]
    for number, (key, what, stop) in enumerate(zip(CAMERAS, ("part", "carrier"), ("pick", "place"))):
        if found[key] is None or frames[number] is None:
            continue
        eye, angle = lens(found[key])
        if what not in s or stop not in s:
            continue
        top = frames[number][2, 3] + s[what][2]
        middle = frames[number] @ [s[stop], 0, s[what][2], 1]
        camera = {"eye": eye, "size": PIXELS, "angle": angle, "distance": float(eye.Base.z - top)}
        s["cameras"][number] = camera
        if camera["distance"] < 50:
            wrong[key] = tr("It hangs too low.")
            continue
        reach = s["size"] / 2 + s["scatter"] if number == 0 else (
            math.hypot(*s["carrier"][:2]) / 2 + s["play"])
        if number == 0 and s["turn"] < .2:
            corners = [(x * s["part"][0] / 2, y * (s["part"][1] / 2 + s["scatter"]))
                       for x in (-1.1, 1.1) for y in (-1.1, 1.1)]
        elif number == 1:
            a, b = s["carrier"][:2] if not s["across"] else s["carrier"][1::-1]
            corners = [(x * a / 2, y * b / 2) for x in (-1.05, 1.05) for y in (-1.05, 1.05)]
        else:
            corners = [(reach * math.cos(a), reach * math.sin(a)) for a in np.linspace(0, 6.3, 25)]
        points = np.array([(frames[number] @ [s[stop] + x, y, 0, 1])[:2] for x, y in corners])
        pixels = in_picture(camera, points, float(middle[2]))
        if pixels is None or (pixels < 20).any() or (pixels > np.array(PIXELS) - 20).any():
            wrong[key] = tr("It does not see all of the place where things stop. “Set in place” "
                            "moves it there.")


def on_plane(camera, pixels, height):
    """Places in the document of points in a picture that lie at a height."""
    import numpy as np

    f, (wide, high) = robotcamera.focal(camera), camera["size"]
    pose = robot._matrix(camera["eye"])
    ways = np.column_stack([(pixels[:, 0] - wide / 2) / f, (pixels[:, 1] - high / 2) / f,
                            np.ones(len(pixels))]) @ pose[:3, :3].T
    return pose[:3, 3] + ways * ((height - pose[2, 3]) / ways[:, 2])[:, None]


def in_picture(camera, points, height):
    """Pixels of places in the document, or None if some are behind the camera."""
    import numpy as np

    f, (wide, high) = robotcamera.focal(camera), camera["size"]
    seen = np.column_stack([points, np.full(len(points), height), np.ones(len(points))]) @ (
        np.linalg.inv(robot._matrix(camera["eye"])).T)
    if (seen[:, 2] < 1).any():
        return None
    return seen[:, :2] / seen[:, 2:3] * f + [wide / 2, high / 2]


# --- what the robot can do ---------------------------------------------------------------------------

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
        a, b, c = s["part"]
        self.part = np.array([(x, y, z) for x in np.linspace(-a / 2, a / 2, 9)
                              for y in np.linspace(-b / 2, b / 2, 6) for z in (0, c)])
        turns = np.linspace(0, 2 * math.pi, 24, endpoint=False)
        self.any = np.array([(s["size"] / 2 * math.cos(t), s["size"] / 2 * math.sin(t), z)
                             for t in turns for z in (0, c)])  # the part, however it is turned
        self.back = [np.linalg.inv(robot._matrix(c["eye"])) for c in self.cameras]

    def clear(self, camera, axes, held=None, turning=False):
        links_ = self.chain.links(axes)
        found, back = self.cameras[camera], self.back[camera] @ self.foot
        f, (wide, high) = robotcamera.focal(found), found["size"]
        clouds = list(zip(links_, self.clouds))[1:]  # the foot stands still, beside the pictures
        if held is not None:
            clouds.append((links_[-1] @ self.chain.tool @ held, self.any if turning else self.part))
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
        return back @ stacking.flat(*place, z, yaw) @ np.diag([1., -1., -1., 1.])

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
            found = stacking.spun(arm, goal(heights[0]) @ stacking.flat(0, 0, 0, half), start)
            if not found:
                continue
            q = now = min(found, key=lambda a: abs(a[-1]))
            for z in heights[1:]:
                want = arm.tip(q).copy()
                want[2, 3] = goal(z)[2, 3]
                now, miss = arm.solve(want, now)
                if now is None or miss > stacking.TILT:
                    break
            else:
                if not any(np.abs(q[:-1] - o[:-1]).max() < .01 for o in out):
                    out.append(q)
                break
    return out


_ready = {}


def ready(owner, s):
    """Completes a layout without faults: heights, and the arm over both places and waiting.

    Raises robot.Unfit with the reason if the robot cannot do it.
    """
    key = mark(owner), tuple(sorted((k, str(v)) for k, v in s.items() if k in (
        "stack", "scatter", "speed_in", "speed_out")))
    if key in _ready:
        found = _ready[key]
        if isinstance(found, str):
            raise robot.Unfit(found)
        return dict(s, **found)
    if len(_ready) > 20:
        _ready.clear()
    try:
        found = _ready[key] = _able(owner, s)
    except robot.Unfit as error:
        _ready[key] = str(error)
        raise
    return dict(s, **found)


def _able(owner, s):
    import numpy as np

    sight = Sight(owner, s)
    spots = [s["belts"][n] @ [s[k], 0, 0, 1] for n, k in enumerate(("pick", "place"))]
    yaws = [math.atan2(f[1, 0], f[0, 0]) for f in s["belts"]]
    yaws[1] += math.pi / 2 if s["across"] else 0
    for gap in GAPS:
        travel = s["highest"] + gap
        ways = [ways_to(owner, spot[:2], yaw, [travel, max(own), min(own)])
                for spot, yaw, own in zip(spots, yaws, s["heights"])]
        if all(ways):
            break
    else:
        for spot, yaw, own, text in zip(spots, yaws, s["heights"], (
                N("The robot does not reach the place where the parts stop on belt 1, or not "
                  "deep enough."),
                N("The robot does not reach the place where the carriers stop on belt 2, or not "
                  "deep enough."))):
            if not ways_to(owner, spot[:2], yaw, [max(own) + GAPS[-1], max(own), min(own)]):
                raise robot.Unfit(tr(text))
        raise robot.Unfit(tr("The robot cannot lift the parts high enough to carry them across."))
    held = robot._matrix(App.Placement(V(0, 0, s["part"][2]), App.Rotation(V(1, 0, 0), 180)))

    def cost(pair):
        one, two = pair
        return (np.abs(one - two)[:-1].max() + 2 * (not sight.clear(1, one, held, True))
                + 2 * (not sight.clear(0, two, held, True)))

    pick, place = min(((a, b) for a in ways[0] for b in ways[1]), key=cost)
    lift = min(LIFT, s["part"][2] + gap)
    out = {"travel": travel, "lift": lift, "seeds": [pick, place]}
    out["seeds"].append(_wait(owner, sight, held, pick, place, travel))
    return out


def _wait(owner, sight, held, pick, place, travel):
    """A place beside both pictures, near the way from one belt to the other."""
    import numpy as np

    arm, foot = robot.chain(owner), robot._matrix(owner.getGlobalPlacement())
    back = np.linalg.inv(foot)
    tips = [(foot @ arm.tip(q))[:3, 3] - foot[:3, 3] for q in (pick, place)]
    reach = max(np.hypot(*t[:2]) for t in tips)
    found = []
    for up in (0., 120., 250.):
        for share in np.arange(.3, 1.35, .1):
            for angle in np.radians(np.arange(-180, 180, 12.)):
                at = foot[:2, 3] + share * reach * np.array([math.cos(angle), math.sin(angle)])
                goal = back @ stacking.flat(*at, travel + up, 0) @ np.diag([1., -1, -1, 1])
                start = pick if np.hypot(*(at - foot[:2, 3] - tips[0][:2])) < np.hypot(
                    *(at - foot[:2, 3] - tips[1][:2])) else place
                found.append((max(np.hypot(*(at - foot[:2, 3] - t[:2])) for t in tips), goal, start))
        found.sort(key=lambda f: f[0])
        best = None
        for far, goal, start in found:
            if best is not None and far > best[2]:
                break
            q, miss = arm.solve(goal, start, 30)
            if q is None or arm.count > 4 and miss > .05:
                continue
            q[-1] = start[-1]
            cost = max(np.abs(q - p)[:-1].max() for p in (pick, place)) if arm.count > 4 else max(
                np.abs(q - p)[:2].max() for p in (pick, place))
            if (best is None or cost < best[0]) and all(
                    sight.clear(c, q, held, True) for c in (0, 1)):
                best = cost, q, far + .25 * reach
        if best is not None:
            return best[1]
        found = []
    raise robot.Unfit(tr("The robot finds no place to wait outside both pictures. Move a camera "
                         "away, or make its angle smaller."))


# --- putting things in their place -----------------------------------------------------------------------

def _upright(x, y, z, yaw):
    return App.Placement(V(x, y, z), App.Rotation(V(0, 0, 1), math.degrees(yaw)))


def fitting(owner, key, numbers):
    """(sizes, place) for the thing with a role, so that it suits what is there already."""
    import numpy as np

    s, _wrong, found = measure(owner, numbers)
    foot, arm = robot._matrix(owner.getGlobalPlacement()), robot.chain(owner)
    number, kind = ON[key], KIND[key]
    sizes = dict(cellparts.usual(kind), **(cellparts.sizes(found[key]) if found[key] and (
        cellparts.data(found[key])) else {}))
    front = math.atan2(foot[1, 0], foot[0, 0])
    reach = _reach(arm)
    if key in BELTS:
        other = s["belts"][1 - number]
        sides = [1, -1] if number == 0 else [-1, 1]
        spots = [(foot @ [.52 * reach, side * .5 * reach, 0, 1])[:3] for side in sides]
        if other is not None:
            gap = [abs(on_belt(other, p)[1]) for p in spots]
            spots = [spots[int(np.argmax(gap))] if max(gap) > gap[0] + 1 else spots[0]]
        x, y = spots[0][:2]
        if other is not None and s["wides"][1 - number]:
            sizes["height"] = float(other[2, 3] - foot[2, 3])
        else:
            for high in (60., 100., 150., 200., 300., 400., 500., 600., 750.):
                sizes["height"] = high
                top = foot[2, 3] + high
                if ways_to(owner, (x, y), front, [top + 130, top + 10]):
                    break
        if number == 0:
            size = s.get("size", 255.)
            sizes["width"] = max(sizes["width"], size + 2 * s["scatter"] + 20)
            sizes["length"] = max(1400., 3.2 * size + 500)
            shift = -sizes["length"] / 2 + size / 2 + 90
        else:
            sizes["width"] = max(sizes["width"] if found[key] else 0, (
                s["carrier"][0 if s["across"] else 1] if "carrier" in s else 170.) + 40)
            sizes["length"], shift = max(1800., 4.5 * s.get("pitch_out", 450.)), 0.
        at = [x + shift * math.cos(front), y + shift * math.sin(front), foot[2, 3]]
        return sizes, _upright(*at, front)
    frame, long, wide = s["belts"][number], s["spans"][number], s["wides"][number]
    if frame is None:
        raise robot.Unfit(tr("First the belt."))
    what, stop_key = ("part", "pick") if number == 0 else ("carrier", "place")
    size = s.get("size" if number == 0 else "tray", 290.)
    stop = s.get(stop_key)
    if stop is None or kind == "light" or abs(stop) > long / 2 - size / 2:
        # Where the robot reaches well, before the end of the belt.
        x, y, _z = on_belt(frame, foot[:3, 3])
        ahead = math.sqrt(max((.74 * reach) ** 2 - y * y, 0))
        front_ = (foot @ [1, 0, 0, 0])[:3] @ frame[:3, 0]
        stop = x + math.copysign(ahead, front_ if abs(front_) > .2 else -x)
        limit = long / 2 - size / 2 - 40
        stop = float(np.clip(stop, -limit, limit))
    yaw = math.atan2(frame[1, 0], frame[0, 0])
    floor = frame[2, 3] - cellparts.sizes(found[BELTS[number]])["height"]
    if kind == "light":
        ahead = rest(s, number) if what in s else size / 2 - 30
        x, y, _z = (frame @ [stop + ahead, 0, 0, 1])[:3]
        return dict(sizes, width=wide, height=float(frame[2, 3] - floor)), _upright(
            x, y, floor, yaw)
    x, y, top = (frame @ [stop, 0, 0, 1])[:3]
    if kind == "camera":
        side = 1 if on_belt(frame, foot[:3, 3])[1] < 0 else -1  # the mast is away from the robot
        # Above the arm: its highest point while it picks up something there.
        need, tall = 0., s[what][2] if what in s else 15.
        ways = ways_to(owner, (x, y), yaw, [top + tall + 120, top + tall + 10])
        for q in ways:
            tips = arm.links(q)
            high = max(float((cloud @ (foot @ link)[:3, :3].T + (foot @ link)[:3, 3])[:, 2].max())
                       for cloud, link in list(zip(links(owner), tips))[1:] if len(cloud))
            need = min(need or high, high)
        height = max(LENS, need + 130 - top)
        across = (2 * (s["scatter"] + 20) if number == 0 else 60) + math.hypot(
            *(s[what][:2] if what in s else (230., 110.)))
        angle = 2 * math.degrees(math.atan(
            across * PIXELS[0] / PIXELS[1] / 2 / (height - tall)))
        return dict(sizes, width=max(590., wide + 190), height=float(top + height - floor),
                    angle=math.ceil(angle * 10) / 10), _upright(
                        x, y, floor, yaw + (0 if side > 0 else math.pi))
    if kind == "carrier" and found[key] is None and "part" in s:
        sizes = {"length": s["part"][0] + 60, "width": s["part"][1] + 60, "height": 15.}
    if kind == "carrier" and s["across"]:
        yaw += math.pi / 2
    return sizes, _upright(x, y, top, yaw)


def _reach(arm):
    """How far the arm can hold its tool away from its first axis, about."""
    import numpy as np

    random, best = np.random.default_rng(3), 0.
    for _n in range(300):
        q = random.uniform(arm.low, arm.high)
        tip = arm.tip(np.where(np.abs(q) > 1e5, 0, q))[:3, 3] - arm.point[0]
        best = max(best, float(np.hypot(*tip[:2])))
    return best


def settle(owner, key, numbers):
    """Puts the thing with a role, or a new standard part, in its place. Inside an undo step."""
    obj = roles(owner)[key]
    sizes, place = fitting(owner, key, numbers)
    info = data(owner)
    if obj is None:
        obj = cellparts.add(owner.Document, KIND[key], sizes, label=tr(NAMES[key]))
        group = owner.Document.getObject(info.get("group") or "")
        if group is not None:
            group.addObject(obj)
    elif cellparts.data(obj):
        cellparts._keep(obj, KIND[key], sizes)
    if key in ("part", "carrier"):  # its frame goes to the place, wherever its origin is
        *_size, frame, _flat = lying(obj)
        place = place.multiply(robot._from_matrix(frame).inverse()).multiply(
            obj.getGlobalPlacement())
    outer = obj.getGlobalPlacement().multiply(obj.Placement.inverse())
    obj.Placement = outer.inverse().multiply(place)
    info["roles"] = dict(info.get("roles", {}), **{key: obj.Name})
    store(owner, info)
    return obj


def put_in_place(owner, keys, numbers):
    """Sets or adds several things, one after the other, as one step that can be undone."""
    def make():
        for key in keys:
            settle(owner, key, numbers)

    title = tr(NAMES[keys[0]]) if len(keys) == 1 else tr("Add What Is Missing")
    robot.undoable(owner, title, make)


def missing(owner):
    """Roles nobody has, in the order in which they can be filled: sizes first."""
    found = roles(owner)
    order = ("belt_in", "part", "light_in", "camera_in", "belt_out", "carrier", "light_out",
             "camera_out")
    return [key for key in order if found[key] is None]
