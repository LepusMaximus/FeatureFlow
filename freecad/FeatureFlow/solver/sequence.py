# SPDX-License-Identifier: LGPL-2.1-or-later
"""A robot, belts, light barriers and fixed cameras that work through a list of steps.

The steps come one after the other; only belts run on meanwhile. Whoever needs something on a belt
waits until that stands. Nothing here knows the future: a belt stops because something interrupts
the light, and the robot goes where a photo says.
Units: mm, rad and s. Poses are 4 x 4 matrices; things lie flat, their origin is the middle of
their lower side. Each belt has a frame: the middle of its surface, X the way it runs, Z up.
"""
import math

import numpy as np

from . import kinematics
from .kinematics import STEP, pose, turned

PUSH = 2000.  # mm/s², how fast a belt starts and stops
SCAN, DELAY = .004, .008  # s, how often a light barrier is read, and until the belt reacts
SETTLE = .1  # s between standstill and photo
LOOK = .15  # s until a photo is evaluated
CLAMP = .25  # s for the pin that pulls something into its place
LIFT, GAPS = 50., (85., 60., 40., 25.)  # mm: the slow way down, and air below a part on its way
MOST = 5000  # steps in a run
TILT = 1e-4  # rad by which an arm may miss a direction
Z = np.array([0., 0., 1.])


class Fault(Exception):
    """The sequence stops: (reason, name of what it is about)."""


def flat(x, y, z, angle):
    return pose(turned(Z, angle), (x, y, z))


def spot(move):
    """(x, y, angle) of a flat pose."""
    return np.array([move[0, 3], move[1, 3], math.atan2(move[1, 0], move[0, 0])])


def half(angle):
    """The same direction between -90 and 90 degrees: a bar looks the same after half a turn."""
    return (angle + math.pi / 2) % math.pi - math.pi / 2


def folded(angle, turns=2):
    """The smallest turn to what looks the same. turns: how often it does in a full turn, 0: always."""
    if turns == 0:
        return 0.
    part = 2 * math.pi / turns
    return (angle + part / 2) % part - part / 2


def beside(one, two, turns=2):
    """How far a place is from another: along and across the other one, and turned."""
    x, y = one[0] - two[0], one[1] - two[1]
    c, s = math.cos(two[2]), math.sin(two[2])
    return np.array([c * x + s * y, c * y - s * x, folded(one[2] - two[2], turns)])


def brake(speed):
    """How far a belt runs on after the signal, on average."""
    return speed * (SCAN / 2 + DELAY) + speed * speed / 2 / PUSH


def spun(chain, goal, start):
    """Ways to reach a pose that differ in full turns of the last axis."""
    start = np.array(start, float)
    if chain.turn[-1]:  # the last axis is turned first, as well as it can
        def off(angle):
            tip = chain.tip(np.append(start[:-1], angle))
            return np.linalg.norm(kinematics.twist(goal[:3, :3] @ tip[:3, :3].T))

        low, high = np.maximum(chain.low[-1], -math.pi), np.minimum(chain.high[-1], math.pi)
        start[-1] = min(np.linspace(low, high, 25), key=off)
    q, miss = chain.solve(goal, start)
    if q is None or miss > TILT:
        return []
    if not chain.turn[-1]:
        return [q]
    out = []
    for n in range(-3, 4):
        angle = q[-1] + 2 * math.pi * n
        if .97 * chain.low[-1] <= angle <= .97 * chain.high[-1]:
            out.append(np.append(q[:-1], angle))
    return out


class Belt:
    """It starts when told and stops when the light barrier is interrupted."""

    def __init__(self, speed):
        self.speed, self.runs = speed, []  # [(start, begin of braking)]

    @staticmethod
    def _along(t, v, a, brake):
        top = min(v, a * brake)
        up, rest = top / a, np.clip(t - brake, 0, top / a)
        t = np.clip(t, 0, brake)
        return np.where(t < up, .5 * a * t * t, top * (t - up / 2)) + (
            top * rest - .5 * a * rest * rest)

    def travel(self, t):
        t = np.asarray(t, float)
        out = np.zeros(t.shape)
        for start, brake in self.runs:
            out = out + self._along(t - start, self.speed, PUSH, brake - start)
        return out

    def rate(self, t):
        t = np.asarray(t, float)
        out = np.zeros(t.shape)
        for start, brake in self.runs:
            top = min(self.speed, PUSH * (brake - start))
            out = out + np.clip(np.minimum(PUSH * (t - start), top - PUSH * (t - brake)), 0, top)
        return out

    def run(self, start, distance):
        """Runs until something has come that far. (time of the signal, time of standstill)"""
        v, distance = self.speed, max(distance, 0.)
        ramp = v * v / 2 / PUSH
        need = math.sqrt(2 * distance / PUSH) if distance < ramp else (
            distance / v + v / 2 / PUSH)
        signal = start + need
        brake = math.ceil(signal / SCAN) * SCAN + DELAY
        self.runs.append((start, brake))
        return signal, brake + min(v, PUSH * (brake - start)) / PUSH


class Arm:
    """What the robot has done up to now."""

    def __init__(self, chain, start):
        self.chain, self.q, self.time, self.done = chain, np.array(start, float), 0., []

    def go(self, steps, part):
        """Adds moves; returns when each of them begins and ends."""
        made = kinematics.plan(self.chain, steps, self.q)
        hard = [p for p in made["problems"] if p[1] != "slow"]
        if hard:
            raise Fault("reach", part)
        begin = self.time
        self.done.append((begin, made["times"], made["axes"]))
        self.q, self.time = made["axes"][-1], begin + float(made["times"][-1])
        return [(begin + a, begin + b) for a, b in made["spans"]]

    def hold(self, until):
        self.time = max(self.time, until)

    def at(self, times):
        times = np.atleast_1d(np.asarray(times, float))
        out = np.repeat((self.done[0][2][0] if self.done else self.q)[None], len(times), 0)
        for begin, own, axes in self.done:
            on = times >= begin
            out[on] = np.column_stack([np.interp(times[on] - begin, own, c) for c in axes.T])
        return out


def parts_of(steps):
    """The list as a tree: [(number, step, [what is repeated])]. A missing end is at the end."""
    root, stack = [], []
    here = root
    for number, step in enumerate(steps):
        if step["kind"] == "end":
            if stack:
                here = stack.pop()
            continue
        own = []
        here.append((number, step, own))
        if step["kind"] == "repeat":
            stack.append(here)
            here = own
    return root


class Item:
    """One thing of a run: where it is from when on.

    lies: [(time, "belt", "item", "tool" or "world", name or number, pose there, way)]. The way
    is how a pin shifts it on its belt in the time after that.
    """

    def __init__(self, thing, size, form, *first):
        self.thing, self.size, self.form, self.lies = thing, size, form, [(-1., *first)]

    def ahead(self, angle):
        """How far it reaches ahead of its middle when it is turned."""
        return self.form.ahead(angle)

    def at(self, t):
        return next(e for e in reversed(self.lies) if e[0] <= t + 1e-9 or e is self.lies[0])


class Cell:
    """layout: belts {name: frame, span, wide, speed, thing, scatter, turn, pin, gap, angle (of
    the things on it), first (where the first one lies, or None: it comes to the light)}, lights
    {name: belt, x}, cameras {name: belts (in its picture), sees (a place is in its picture),
    spot}, things {name: length, width, height}, forms {name: see forms.py},
    grips {name: where to hold it (x, y, height, angle, ...) in its frame, or None}, still [(thing, pose)], ptp, lin, slip, repeat,
    seed.

    help has clear(camera, axes, thing, pose in the tool or None): whether a camera sees nothing
    of the robot; ways(place, angle, heights): axes that bring the tool there; and aside(axes of
    the places, height, thing): axes beside all pictures, or None.
    """

    def __init__(self, chain, foot, home, layout, steps, rounds, help_):
        self.chain, self.foot, self.layout, self.help = chain, foot, layout, help_
        self.back = np.linalg.inv(foot)
        self.steps, self.tree, self.rounds = steps, parts_of(steps), rounds
        self.arm = Arm(chain, home)
        self.belts = {name: Belt(b["speed"]) for name, b in layout["belts"].items()}
        self.still = dict.fromkeys(self.belts, 0.)  # when each belt stands
        self.random = np.random.default_rng(layout["seed"])
        self.items, self.queue = [], {}
        for thing, place in layout["still"]:
            self.items.append(Item(thing, layout["things"][thing], layout["forms"][thing],
                                   "world", None, place, None))
        for name in self.belts:
            self._supply(name)
        self.seen, self.seeds, self.placed = {}, {}, {}
        self.held_ = None  # (number of the thing in the tool, its pose there)
        self.events, self.rows, self.marks = [], [], []
        self.now = None  # number of the step at work
        self._beside = None
        self.end = 0.

    # --- where things are -------------------------------------------------------------------
    def _supply(self, name):
        """Things on a belt as far back as they can be seen, one after the other."""
        belt, s = self.layout["belts"][name], self.layout
        if belt["thing"] is None:
            return
        long, wide, _high = size = s["things"][belt["thing"]]
        turned_ = belt["turn"] > .2 and not belt["pin"]
        c, n = abs(math.cos(belt["angle"])), abs(math.sin(belt["angle"]))
        pitch = belt["gap"] + (math.hypot(long, wide) if turned_ else long * c + wide * n)
        far = -belt["span"] / 2 - float(self.belts[name].travel(1e9)) - pitch
        last = self.queue.get(name)
        while last is None or last > far:
            dy, turn = self.random.uniform(-1, 1, 2) * [belt["scatter"], belt["turn"]]
            if last is None and belt["first"] is not None:
                last, dy, turn = belt["first"][0], belt["first"][1], belt["first"][2] - belt["angle"]
            else:
                before = last if last is not None else self._rest(name)
                last = before - pitch * (1 + (0 if belt["pin"] else self.random.uniform(-.06, .06)))
            if belt["pin"]:
                dy = turn = 0.
            self.items.append(Item(belt["thing"], size, s["forms"][
                belt["thing"]], "belt", name, flat(
                last, dy, 0, belt["angle"] + turn), None))
            self.queue[name] = last

    def _rest(self, name):
        """Where the middle of a thing comes to rest before the first light of a belt."""
        belt = self.layout["belts"][name]
        x = min((l["x"] for l in self.layout["lights"].values() if l["belt"] == name), default=0.)
        return x - self.layout["forms"][belt["thing"]].ahead(belt["angle"]) + brake(
            belt["speed"])

    @staticmethod
    def _reach(size, angle):
        """How far something reaches ahead of its middle."""
        return abs(size[0] / 2 * math.cos(angle)) + abs(size[1] / 2 * math.sin(angle))

    def pose(self, i, t):
        item = self.items[i]
        since, kind, ref, place, way = item.at(t)
        if kind == "belt":
            if way is not None:
                share = min(max((t - since) / CLAMP, 0.), 1.)
                x, y, angle = spot(place) + share * np.array(way)
                place = flat(x, y, place[2, 3], angle)
            return self.layout["belts"][ref]["frame"] @ flat(
                float(self.belts[ref].travel(t)), 0, 0, 0) @ place
        if kind == "item":
            return self.pose(ref, t) @ place
        return self.tip(t) @ place if kind == "tool" else place

    def root(self, i, t):
        """What carries a thing at last: (number of the lowest thing, its place)."""
        entry = self.items[i].at(t)
        while entry[1] == "item":
            i = entry[2]
            entry = self.items[i].at(t)
        return i, entry

    def there(self, i, t):
        """Whether a thing is in the cell: on a belt only between its ends."""
        low, entry = self.root(i, t)
        if entry[1] != "belt":
            return True
        belt = self.layout["belts"][entry[2]]
        x, _y, angle = spot(np.linalg.inv(belt["frame"]) @ self.pose(low, t))
        return abs(x) <= belt["span"] / 2 - self._reach(self.items[low].size, angle)

    def scene(self, t):
        """{thing: {number: pose}} of all that is in the cell."""
        out = {name: {} for name in self.layout["things"]}
        for i, item in enumerate(self.items):
            if self.there(i, t):
                out[item.thing][i] = self.pose(i, t)
        return out

    def tip(self, t):
        return self.foot @ self.chain.tip(self.arm.at(t)[0])

    def held(self, t):
        """(number, pose in the tool) of what is in the gripper, or None."""
        for i, item in enumerate(self.items):
            entry = item.at(t)
            if entry[1] == "tool":
                return i, entry[3]
        return None

    def on_top(self, point, t, skip=None):
        """The highest thing at a place, or None."""
        best = None
        for i, item in enumerate(self.items):
            if i == skip or item.at(t)[1] == "tool":
                continue
            place = self.pose(i, t)
            u, v = (place[:2, :2].T @ (np.asarray(point[:2], float) - place[:2, 3]))
            if abs(u) <= item.size[0] / 2 and abs(v) <= item.size[1] / 2 and self.there(i, t):
                top = place[2, 3] + item.size[2]
                if best is None or top > best[1]:
                    best = i, float(top)
        return best

    def belt_at(self, point):
        for name, belt in self.layout["belts"].items():
            x, y, _z, _one = np.linalg.inv(belt["frame"]) @ [*point[:2], belt["frame"][2, 3], 1.]
            if abs(x) <= belt["span"] / 2 and abs(y) <= belt["wide"] / 2:
                return name
        return None

    # --- what happens -----------------------------------------------------------------------
    def note(self, time, what, name=None):
        self.events.append((float(time), what, name))

    def _belt(self, step):
        """A belt starts. The next step does not wait for it."""
        name = step["belt"]
        belt, drive = self.layout["belts"][name], self.belts[name]
        start = max(self.arm.time, self.still[name])
        if step["until"]:
            light = self.layout["lights"][step["until"]]
            back, best = np.linalg.inv(belt["frame"]), None
            for i, item in enumerate(self.items):
                entry = item.at(start)
                if entry[1] == "belt" and entry[2] == name:
                    x, _y, angle = spot(back @ self.pose(i, start))
                    ahead = light["x"] - item.ahead(angle) - x
                    if ahead > 1e-6 and (best is None or ahead < best[0]):
                        best = ahead, i
            if best is None:
                raise Fault("empty", name)
            ahead, which = best
        else:
            ahead, which = step["way"] - brake(belt["speed"]), None
        self.note(start, "belt_on", name)
        signal, still = drive.run(start, ahead)
        if step["until"]:
            self.note(signal, "light", step["until"])
        self.note(still, "belt_off", name)
        if which is not None and belt["pin"] and self.items[which].thing == belt["thing"]:
            place = self.items[which].at(still)[3]
            want = self._rest(name) + 3 - float(drive.travel(still)) + (
                light["x"] - min(l["x"] for l in self.layout["lights"].values()
                                 if l["belt"] == name))
            dx, dy, turn = self.random.uniform(-1, 1, 3) * [
                belt["scatter"], belt["scatter"], belt["turn"]]
            own = spot(place)
            way = (want + dx - own[0], dy - own[1], belt["angle"] + turn - own[2])
            self.items[which].lies.append((still, "belt", name, place, way))
            still += CLAMP
            self.note(still, "pinned", name)
            after = flat(*(own + way)[:2], place[2, 3], (own + way)[2])
            self.items[which].lies.append((still, "belt", name, after, None))
        self.still[name] = still
        self._supply(name)

    def _photo(self, step):
        name = step["camera"]
        camera, arm = self.layout["cameras"][name], self.arm
        ready = max([arm.time, *(self.still[b] for b in camera["belts"])])
        if not self.help.clear(name, arm.q, *self._load()):
            self._aside(name)
        t = max(ready, arm.time) + SETTLE
        # What the controller expects there: the thing that lies on top, nearest to the middle.
        under = {self.items[i].at(t)[2] for i in range(len(self.items))
                 if self.items[i].at(t)[1] == "item"}
        best = None
        for i, item in enumerate(self.items):
            if item.at(t)[1] == "tool" or not self.there(i, t):
                continue
            if step.get("thing") and item.thing != step["thing"] or (
                    not step.get("thing") and i in under):
                continue
            place = self.pose(i, t)
            if camera["sees"](place[:3, 3]):
                off = math.dist(place[:2, 3], camera["spot"][:2])
                if best is None or off < best[0]:
                    best = off, i, float(place[2, 3] + item.size[2])
        if best is None:
            raise Fault("nothing", name)
        seen = yield name, t, best[1], best[2]
        if seen is None:
            raise Fault("lost", name)
        self.note(t, "photo", name)
        # Of all ways it could point, the one that is nearest to how things should lie here.
        seen = np.array(seen, float)
        seen[2] = camera["spot"][2] + folded(seen[2] - camera["spot"][2], self.items[best[1]].form.turns)
        self.seen[name] = seen, best[1], t
        arm.hold(t + LOOK)

    def _load(self):
        if self.held_ is None:
            return None, None
        return self.items[self.held_[0]].thing, self.held_[1]

    def _aside(self, name):
        """Out of all pictures, near the ways of the robot."""
        poses = [q for q in self.seeds.values()] or [self.arm.q]
        if self._beside is None or self._beside[0] != len(poses):
            high = self._travel(0.) + GAPS[0]
            self._beside = len(poses), self.help.aside(poses, high, self._load()[0])
        goal = self._beside[1]
        if goal is None:
            raise Fault("view", name)
        goal = goal.copy()
        goal[-1] = self.arm.q[-1]
        self.arm.go([{"kind": "ptp", "joints": goal, "speed": self.layout["ptp"], "blend": 0.}],
                    name)

    def _travel(self, carried):
        """The lowest height at which the tool can carry something over everything."""
        t = self.arm.time
        tops = [b["frame"][2, 3] for b in self.layout["belts"].values()] + [
            self.pose(i, t)[2, 3] + item.size[2] for i, item in enumerate(self.items)
            if item.at(t)[1] != "tool" and self.there(i, t)]
        return float(max(tops, default=self.foot[2, 3])) + carried

    def goal(self, place, height, angle):
        return self.back @ flat(place[0], place[1], height, angle) @ np.diag([1., -1., -1., 1.])

    def _axes(self, seed, places, height):
        """(axes that bring the tool there, which place) for the place with the smallest turn."""
        now, best = self.arm.q[-1], None
        for place in places:
            for q in spun(self.chain, self.goal(place, height, place[2]), seed):
                if best is None or abs(q[-1] - now) < abs(best[0][-1] - now):
                    best = q, place
        return best

    def _way(self, seed, places, height, travel, lift):
        found = self._axes(seed, places, travel)
        if found is None:
            return None
        above, place = found
        ways, goal = [above], self.chain.tip(above)
        for z in (height + lift, height):
            goal = goal.copy()
            goal[:3, 3] = self.goal(place, z, place[2])[:3, 3]
            q, miss = self.chain.solve(goal, ways[-1])
            if q is None or miss > TILT:
                return None
            ways.append(q)
        return ways

    def _moves(self, station, places, height, carried, grip):
        """Over the place, down, close or open, and up again. places: (x, y, angle) of the tool,
        each as good as the others."""
        s, base = self.layout, self._travel(carried)
        found, place = None, places[0]
        for gap in GAPS:
            travel = max(base, height) + gap
            lift = min(LIFT, .6 * (travel - height))
            if station in self.seeds:
                found = self._way(self.seeds[station], places, height, travel, lift)
            if found is None:
                ways = self.help.ways(place[:2], place[2], [travel, height + lift, height])
                if ways:
                    load = self._load()
                    others = [c for c in self._cameras() if not s["cameras"][c]["sees"](
                        (*place[:2], height))]
                    ways.sort(key=lambda q: np.abs(q - self.arm.q)[:-1].max() + 2 * sum(
                        not self.help.clear(c, q, *load) for c in others))
                    for way in ways:
                        found = self._way(way, places, height, travel, lift)
                        if found is not None:
                            self.seeds[station] = way
                            break
            if found is not None:
                break
        if found is None:
            raise self._too_far(places[0], height, carried)
        above, near, at = found
        out = [{"kind": "ptp", "joints": near, "speed": s["ptp"], "blend": .4 * lift}]
        if travel - height > 2.5 * LIFT + carried:  # down between other things
            out = [{"kind": "ptp", "joints": above, "speed": s["ptp"], "blend": 0.},
                   {"kind": "lin", "joints": near, "speed": 2 * s["lin"], "blend": .4 * lift}]
        return out + [{"kind": "lin", "joints": at, "speed": s["lin"], "blend": 0.},
                      {"kind": grip},
                      {"kind": "lin", "joints": above, "speed": 2 * s["lin"], "blend": 0.}]

    def _level(self, i, t):
        """How many things lie under one."""
        level = 0
        while self.items[i].at(t)[1] == "item":
            i, level = self.items[i].at(t)[2], level + 1
        return level

    def _alike(self, i, t):
        """How many of the same things lie on top of each other, up to this one."""
        kind, many = self.items[i].thing, 1
        while self.items[i].at(t)[1] == "item":
            i = self.items[i].at(t)[2]
            many += self.items[i].thing == kind
        return many

    def _too_far(self, place, height, carried):
        """What is wrong with a place: is it out of reach, or only because a stack is so high?"""
        t = self.arm.time
        high = max((self._alike(i, t) for i in range(len(self.items))), default=0)
        if high > 1:
            floor = [b["frame"][2, 3] for b in self.layout["belts"].values()]
            low = min(height, max(floor, default=self.foot[2, 3]) + 2 * carried)
            if self.help.ways(place[:2], place[2], [low + carried + GAPS[-1], low]):
                return Fault("high", high)
        return Fault("reach", None)

    def _cameras(self):
        return {s["camera"] for s in self.steps if s["kind"] == "photo"}

    def _target(self, step):
        """(x, y, angle), what was seen there or None, name of the place."""
        if step["at"]:
            if step["at"] not in self.seen:
                raise Fault("unseen", step["at"])
            place, which, _time = self.seen[step["at"]]
            return place, which, step["at"]
        x, y, _z, angle = step["point"]
        return np.array([x, y, math.radians(angle)]), None, self.now

    def _pick(self, step):
        if self.held_ is not None:
            raise Fault("full", None)
        place, which, station = self._target(step)
        belt, arm = self.belt_at(place), self.arm
        arm.hold(self.still.get(belt, 0.))
        found = self.on_top(place, arm.time)
        if found is None:
            raise Fault("bare", None)
        i = found[0] if which is None else which
        item, begin = self.items[i], arm.time
        hold = self.layout["grips"][item.thing]
        if hold is None:
            raise Fault("hold", item.thing)
        base = self.pose(i, begin)[2, 3]
        hand = spot(flat(*place[:2], 0, place[2]) @ flat(*hold[:2], 0, hold[3]))
        spans = arm.go(self._moves(station, [hand, hand + [0, 0, math.pi]], base + hold[2],
                                   item.size[2], "close"), None)
        closed = spans[-2][1]
        # How the part is in the tool, as far as the controller knows.
        self.known = np.linalg.inv(self.tip(closed)) @ flat(*place[:2], base, place[2])
        real = self.pose(i, closed).copy()
        slip = self.layout["slip"]
        real[:2, 3] += self.random.uniform(-slip, slip, 2)
        grip = np.linalg.inv(self.tip(closed)) @ real
        item.lies.append((closed, "tool", None, grip, None))
        self.held_ = i, grip
        self.note(closed, "grip", item.thing)
        spot_ = self.layout["cameras"][step["at"]]["spot"] if step["at"] else place
        photo = self.seen[step["at"]][2] if step["at"] else None
        self.taken = {"begin": begin, "photo": photo, "seen": place, "grip": beside(
            place, spot_, item.form.turns)}
        if step["at"]:  # taken away: to go there again needs a new photo
            del self.seen[step["at"]]

    def _place(self, step):
        if self.held_ is None:
            raise Fault("none", None)
        place, which, station = self._target(step)
        number, many = self.placed.get(self.now, 0), step["nx"] * step["ny"]
        self.placed[self.now] = number + 1
        column, line = number % many % step["nx"], number % many // step["nx"]
        shift = flat(step["x"] + (column - (step["nx"] - 1) / 2) * step["dx"],
                     step["y"] + (line - (step["ny"] - 1) / 2) * step["dy"], 0,
                     math.radians(step["turn"]))
        want = flat(*place[:2], 0, place[2]) @ shift
        aim = spot(want)
        arm, (i, grip) = self.arm, self.held_
        belt = self.belt_at(aim)
        arm.hold(self.still.get(belt, 0.))
        begin, item = arm.time, self.items[i]
        under = self._below(item, want, begin, i)
        if under is not None:
            floor = under[1]
        elif belt is not None:
            floor = self.layout["belts"][belt]["frame"][2, 3]
        else:
            floor = step["point"][2]
        back, places = np.linalg.inv(self.known), []
        for n in range(item.form.turns or 24):
            hand = want @ flat(0, 0, 0, 2 * math.pi * n / (item.form.turns or 24)) @ back
            places.append(spot(hand @ np.diag([1., -1., -1., 1.])))
        high = floor + self.layout["grips"][item.thing][2]
        way = arm.go(self._moves(station, places, high, item.size[2], "open"), None)
        opened, loose = way[-2][1], self.layout["repeat"]
        lying = self.tip(opened) @ grip
        lying[:2, 3] += self.random.uniform(-loose, loose, 2)
        lying[2, 3] = floor  # it lies flat
        if under is not None:
            entry = "item", under[0], np.linalg.inv(self.pose(under[0], opened)) @ lying, None
        elif belt is not None:
            entry = "belt", belt, np.linalg.inv(self.layout["belts"][belt]["frame"] @ flat(
                float(self.belts[belt].travel(opened)), 0, 0, 0)) @ lying, None
        else:
            entry = "world", None, lying, None
        item.lies.append((opened, *entry))
        self.held_ = None
        self.note(opened, "release", item.thing)
        # Measured from where the thing that the camera saw really is.
        real = want if which is None else self.pose(which, opened) @ shift
        before = self.rows[-1]["end"] if self.rows else None
        taken = self.taken
        self.rows.append({
            "part": len(self.rows), "item": i, "thing": item.thing, "level": self._level(i, opened),
            "on": self.items[under[0]].thing if under else belt, "photo": taken["photo"],
            "seen": taken["seen"], "grip": taken["grip"], "under": aim,
            "place": beside(place, self.layout["cameras"][step["at"]]["spot"]
                            if step["at"] else place, self.items[which].form.turns
                            if which is not None else 1),
            "off": self._off(spot(lying), spot(real), item, which), "begin": taken["begin"], "end": arm.time,
            "cycle": arm.time - before if before is not None else None})

    def _off(self, lies, should, item, which):
        """How far it lies from its place. What it lies on may look the same after a turn, too."""
        turns = [item.form.turns] + ([self.items[which].form.turns] if which is not None else [])
        return min((beside(lies, should, n) for n in turns), key=lambda o: abs(o[2]))

    def _below(self, item, place, t, skip):
        """(number, height) of the thing that something comes to lie on, or None."""
        best, far = None, math.hypot(*item.size[:2])
        for i, other in enumerate(self.items):
            if i == skip or other.at(t)[1] == "tool":
                continue
            there = self.pose(i, t)
            if math.dist(there[:2, 3], place[:2, 3]) > (far + math.hypot(*other.size[:2])) or (
                    not self.there(i, t)):
                continue
            height = item.form.rests_on(place, other.form, there)
            if math.isfinite(height) and (best is None or height > best[1]):
                best = i, height
        return best

    def _move(self, step):
        self.arm.go([{"kind": "lin" if step["line"] else "ptp", "joints": self.help.inner(
            step["joints"]), "speed": self.layout["lin" if step["line"] else "ptp"] * (
                2 if step["line"] else 1), "blend": 0.}], None)

    def _do(self, tree):
        for number, step, own in tree:
            self.now = number
            if len(self.marks) >= MOST:
                raise Fault("long", None)
            self.marks.append((self.arm.time, number))
            kind = step["kind"]
            if kind == "repeat":
                for _n in range(step["times"]):
                    yield from self._do(own)
            elif kind == "photo":
                yield from self._photo(step)
            elif kind == "wait":
                self.arm.hold(self.arm.time + step["time"])
            else:
                getattr(self, "_" + kind)(step)

    def run(self):
        """A generator: yields (camera, time, number of the thing, height of the surface to look
        at) for each photo and wants (x, y, angle) in the document, or None, sent back."""
        for self.round in range(self.rounds):
            yield from self._do(self.tree)
        self.end = max([self.arm.time, *self.still.values()]) + .3

    def step_at(self, t):
        """The number of the step at work."""
        return next((n for since, n in reversed(self.marks) if since <= t + 1e-9), None)

    def record(self):
        """All over time: times, axes, tips, speeds of the tool, the axes and the belts."""
        times = np.linspace(0, self.end, int(math.ceil(self.end / STEP)) + 1)
        axes = self.arm.at(times)
        tips = np.array([self.foot @ self.chain.tip(q) for q in axes])
        gap = times[1] - times[0]
        speed = np.linalg.norm(np.gradient(tips[:, :3, 3], axis=0), axis=1) / gap
        rates = np.gradient(axes, axis=0) / gap
        for row in self.rows:
            on = (times >= row["begin"]) & (times <= row["end"])
            row["fastest"], row["mean"] = float(speed[on].max()), float(speed[on].mean())
            share = np.abs(rates[on]).max(0) / self.chain.speed
            row["axis"], row["share"] = int(share.argmax()), float(share.max())
        self.events.sort(key=lambda e: e[0])
        return {"times": times, "axes": axes, "tips": tips, "speed": speed, "rates": rates,
                "belts": {n: b.rate(times) for n, b in self.belts.items()}}
