# SPDX-License-Identifier: LGPL-2.1-or-later
"""The camera on the robot as part of a sequence with belts: where the robot holds it, and what it
sees from there."""
import math

import FreeCAD as App
import numpy as np

from . import cellplan, robot, robotcamera
from .solver import sequence
from .solver.kinematics import turned
from .solver.line import HAND


def camera(owner, eye, s):
    """The camera at a pose in the document, as a sequence knows the fixed ones."""
    own = robotcamera.data(owner)
    found = {"eye": eye, "size": tuple(own["size"]), "angle": own["angle"]}
    look = eye.Rotation.multVec(App.Vector(0, 0, 1))

    def sees(point):
        pixels = cellplan.in_picture(found, np.array([point[:2]], float), float(point[2]))
        return pixels is not None and bool(((pixels > 0) & (pixels < found["size"])).all())

    found["sees"] = sees
    found["belts"] = [n for n, b in s["belts"].items() if any(
        sees((b["frame"] @ [x, y, 0, 1])[:3])
        for x in np.linspace(-b["span"] / 2, b["span"] / 2, max(int(b["span"] / 40), 3))
        for y in (-b["wide"] / 2, 0, b["wide"] / 2))]
    # What the camera looks at: on a belt, or on the things that lie about.
    floors = [s["belts"][n]["frame"][2, 3] for n in found["belts"]] or [
        float(p[2, 3]) for _n, p in s["still"] if sees(p[:3, 3])]
    floor = max(floors, default=eye.Base.z - own["distance"])
    found["distance"] = max(float(eye.Base.z - floor), 1.)
    at = eye.Base + look * (found["distance"] / max(-look.z, .1))
    belt = s["belts"][found["belts"][0]] if found["belts"] else None
    frame = belt["frame"] if belt else robot._matrix(owner.getGlobalPlacement())
    found["spot"] = np.array([at.x, at.y, math.atan2(frame[1, 0], frame[0, 0]) + (
        belt["angle"] if belt else 0.)])
    return found


def target(s, steps, number):
    """(place to look at, room it needs, angle) for a photo step, or None."""
    for step in reversed(steps[:number]):
        if step["kind"] != "belt" or step["belt"] not in s["belts"]:
            continue
        belt = s["belts"][step["belt"]]
        light, thing = s["lights"].get(step["until"]), belt["thing"]
        long, wide, high = s["things"][thing] if thing else (100., 100., 0.)
        if light is not None:
            ahead = s["forms"][thing].ahead(belt["angle"]) if thing else 0.
            x = light["x"] - ahead + sequence.brake(belt["speed"])
        elif belt["first"] is not None:
            x = belt["first"][0] + step["way"]
        else:
            continue
        return ((belt["frame"] @ [x, 0, high, 1])[:3], math.hypot(long, wide) + 2 * belt["scatter"],
                math.atan2(belt["frame"][1, 0], belt["frame"][0, 0]))
    wanted = steps[number].get("thing")
    for name, place in reversed(s["still"]):
        if not wanted or name == wanted:
            long, wide, high = s["things"][name]
            return place[:3, 3] + [0, 0, high], math.hypot(long, wide), sequence.spot(place)[2]
    return None


def look_at(owner, point, need, yaw):
    """Axes (as shown) from which the camera looks straight down on a place, or None."""
    found, arm = robotcamera.data(owner), robot.chain(owner)
    flange = robot._matrix(robot._placement(robot.data(owner)["flange"]).multiply(
        robot._placement(found["place"])))
    back = np.linalg.inv(robot._matrix(owner.getGlobalPlacement()))
    far = 1.1 * need * robotcamera.focal(found) / min(found["size"])
    home = robot.inner(owner, robot.data(owner)["home"])
    for share in (1., 1.2, 1.45, .9, .8, .7):
        best = None
        for turn in np.arange(0, 2 * math.pi, math.pi / 8):
            eye = np.eye(4)
            eye[:3, :3] = turned(np.array([0., 0., 1.]), yaw + turn) @ np.diag([1., -1., -1.])
            eye[:3, 3] = np.asarray(point, float) + [0, 0, share * far]
            goal = back @ eye @ np.linalg.inv(flange) @ arm.tool
            start = home
            if arm.turn[0]:  # also with the arm turned to where the place is
                tip = arm.tip(home)[:3, 3]
                way = float(arm.way[0] @ [0, 0, 1]) or 1.
                off = math.atan2(goal[1, 3], goal[0, 3]) - math.atan2(tip[1], tip[0])
                start = home + np.eye(arm.count)[0] * math.copysign(1, way) * (
                    (off + math.pi) % (2 * math.pi) - math.pi)
            q, miss = arm.solve(goal, start, 40)
            if q is None or miss > 1e-3:
                continue
            cost = float(np.abs((q - start) / arm.size).max())
            if best is None or cost < best[0]:
                best = cost, q
        if best is not None:
            return robot.shown(owner, best[1])
    return None


_kept = {}


def joints(owner, s, steps, number):
    """Where the robot stands for a photo step: as the user has said, or a place found here."""
    step = steps[number]
    if step.get("joints"):
        return step["joints"] if len(step["joints"]) == robot.chain(owner).count else None
    found = target(s, steps, number)
    if found is None:
        return None
    key = (getattr(owner, robot.DATA), getattr(owner, robotcamera.CAMERA, ""), str(
        owner.getGlobalPlacement()), str(np.round([*found[0], *found[1:]], 2)))
    if key not in _kept:
        if len(_kept) > 50:
            _kept.clear()
        _kept[key] = look_at(owner, *found)
    return _kept[key]


def at(owner, shown, s):
    return camera(owner, robotcamera.pose(owner, shown), s)


class Help(cellplan.Help):
    """Also knows where the robot holds its own camera."""

    def __init__(self, owner, s, steps):
        super().__init__(owner, s)
        self.s, self.steps = s, steps
        self.clear = lambda name, *rest: name == HAND or self.sight.clear(name, *rest)

    def hand(self, number, _step):
        """(axes, camera) for a photo step, or (None, None)."""
        found = joints(self.owner, self.s, self.steps, number)
        if found is None:
            return None, None
        return robot.inner(self.owner, found), at(self.owner, found, self.s)
