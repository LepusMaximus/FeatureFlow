# SPDX-License-Identifier: LGPL-2.1-or-later
"""A cell that stacks parts: two belts that stop at light barriers, two fixed cameras and a robot.

Nothing here knows the future: a belt stops because a part interrupts the light, the robot goes
where a photo says, and a photo is only taken when the robot is out of the picture.
Units: mm, rad and s. Poses are 4 x 4 matrices; parts lie flat, their origin is the middle of
their lower side.
"""
import math

import numpy as np

from . import kinematics
from .kinematics import STEP, pose, turned

PUSH = 2000.  # mm/s², how fast a belt starts and stops
SCAN, DELAY = .004, .008  # s, how often a light barrier is read, and until the belt reacts
SETTLE = .1  # s between standstill and photo
LOOK = .15  # s until a photo is evaluated
CLAMP = .25  # s for the pin that pulls a carrier into its place
Z = np.array([0., 0., 1.])


class Fault(Exception):
    """The cell stops: (reason, number of the part)."""


def flat(x, y, z, angle):
    return pose(turned(Z, angle), (x, y, z))


def spot(move):
    """(x, y, angle) of a flat pose."""
    return np.array([move[0, 3], move[1, 3], math.atan2(move[1, 0], move[0, 0])])


def half(angle):
    """The same direction between -90 and 90 degrees: a bar looks the same after half a turn."""
    return (angle + math.pi / 2) % math.pi - math.pi / 2


def beside(one, two):
    """How far a place is from another: along and across the other one, and turned."""
    x, y = one[0] - two[0], one[1] - two[1]
    c, s = math.cos(two[2]), math.sin(two[2])
    return np.array([c * x + s * y, c * y - s * x, half(one[2] - two[2])])


def brake(speed):
    """How far a belt runs on after the signal, on average."""
    return speed * (SCAN / 2 + DELAY) + speed * speed / 2 / PUSH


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


class Cell:
    """layout: belt_z, pick (x, y), place (x, y), travel (height of the tool on its way),
    lift, part (length, width, height), carrier (length, width, height), stack, pitch_in,
    pitch_out, speed_in, speed_out, light_in, light_out, ahead (free belt before the first
    carrier's place), scatter, turn, play, play_turn, slip, repeat, ptp, lin, seed.

    clear(camera, axes, held): whether a camera sees nothing of the robot.
    """

    def __init__(self, chain, foot, home, seeds, layout, count, clear):
        self.chain, self.foot, self.layout, self.count = chain, foot, layout, count
        self.back = np.linalg.inv(foot)
        self.seeds, self.clear = seeds, clear  # seeds: axes near pick, place and wait
        self.arm = Arm(chain, home)
        self.belts = Belt(layout["speed_in"]), Belt(layout["speed_out"])
        self.carriers = math.ceil(count / layout["stack"])
        random, s = np.random.default_rng(layout["seed"]), layout
        long, wide, _high = s["part"]
        self.parts, x = [], s["pick"][0]  # where each part lies on the belt at the beginning
        for _k in range(count):
            x -= s["pitch_in"] * (1 + random.uniform(-.06, .06))
            angle = random.uniform(-s["turn"], s["turn"])
            self.parts.append((x, s["pick"][1] + random.uniform(-s["scatter"], s["scatter"]), angle))
        self.reach = [abs(long / 2 * math.cos(p[2])) + abs(wide / 2 * math.sin(p[2]))
                      for p in self.parts]
        # One empty carrier more, which comes in when the last full one leaves.
        self.play = [(*random.uniform(-s["play"], s["play"], 2),
                      random.uniform(-s["play_turn"], s["play_turn"]))
                     for _m in range(self.carriers + 1)]
        # What no camera sees beforehand: slipping when gripped, and the robot itself.
        self.hidden = [(*random.uniform(-s["slip"], s["slip"], 2),
                        *random.uniform(-s["repeat"], s["repeat"], 2)) for _k in range(count)]
        self.fixed = {}  # number of a carrier: (time of the pin, its way)
        self.grips = []  # [(closed, opened, part in the tool, carrier, part on the carrier)]
        self.events, self.rows, self.photos = [], [], []

    # --- where things are -------------------------------------------------------------------
    def on_belt(self, k, t):
        x, y, angle = self.parts[k]
        return flat(x + float(self.belts[0].travel(t)), y, self.layout["belt_z"], angle)

    def carrier(self, m, t):
        s = self.layout
        x = s["place"][0] - (m + 1) * s["pitch_out"] + float(self.belts[1].travel(t))
        y = s["place"][1]
        if m in self.fixed:
            since, way = self.fixed[m]
            share = min(max((t - since) / CLAMP, 0.), 1.)
            return flat(x + share * way[0], y + share * way[1], s["belt_z"], share * way[2])
        return flat(x, y, s["belt_z"], 0.)

    def part(self, k, t):
        if k >= len(self.grips) or t < self.grips[k][0]:
            return self.on_belt(k, t)
        _closed, opened, inside, m, lying = self.grips[k]
        if t < opened:
            return self.tip(t) @ inside
        return self.carrier(m, t) @ lying

    def tip(self, t):
        return self.foot @ self.chain.tip(self.arm.at(t)[0])

    def held(self, t):
        """Number of the part in the gripper, or None."""
        return next((k for k, g in enumerate(self.grips) if g[0] <= t < g[1]), None)

    # --- what happens -----------------------------------------------------------------------
    def note(self, time, what, number=None):
        self.events.append((float(time), what, number))

    def feed(self, k, start):
        """Belt 1 brings part k. Returns when it stands."""
        if k >= self.count:
            return math.inf
        ahead = self.layout["light_in"] - (
            self.on_belt(k, start)[0, 3] + self.reach[k])
        self.note(start, "belt1_on")
        signal, still = self.belts[0].run(start, ahead)
        self.note(signal, "light1", k)
        self.note(still, "belt1_off")
        return still

    def change(self, m, start):
        """Belt 2 brings carrier m, and a pin pulls it into its place. Returns when it is there."""
        s = self.layout
        ahead = s["light_out"] - (self.carrier(m, start)[0, 3] + s["carrier"][0] / 2)
        self.note(start, "belt2_on")
        signal, still = self.belts[1].run(start, ahead)
        self.note(signal, "light2", m)
        self.note(still, "belt2_off")
        dx, dy, angle = self.play[m]
        now = self.carrier(m, still)
        self.fixed[m] = still, (s["place"][0] + dx - now[0, 3], dy, angle)
        self.note(still + CLAMP, "pinned", m)
        return still + CLAMP

    def free(self, camera, since):
        """The first moment at which the robot is out of a camera's picture, or None."""
        t = since
        while True:
            last = t >= self.arm.time
            k = self.held(t)
            if self.clear(camera, self.arm.at(t)[0], self.grips[k][2] if k is not None else None):
                return t
            if last:
                return None
            t = min(t + STEP, self.arm.time)

    def shoot(self, camera, since, number, height):
        """Takes a photo as soon as possible: (where the camera sees the part, when known)."""
        t = self.free(camera, since + SETTLE)
        if t is None:
            raise Fault("view", number)
        seen = yield camera, t, number, height
        if seen is None:
            raise Fault("lost", number)
        self.note(t, "photo%d" % (camera + 1), number)
        return np.array(seen, float), t + LOOK

    def axes(self, seed, place, height, angle):
        """Axes that bring the tool there; of both ways to hold a bar the nearer one."""
        goal = self.back @ flat(place[0], place[1], height, angle) @ np.diag([1., -1., -1., 1.])
        q, miss = self.chain.solve(goal, seed)
        if q is None or miss > 1e-4:
            raise Fault("reach", None)
        most = self.chain.high[3]
        turns = [q[3] + n * math.pi for n in range(-4, 5) if abs(q[3] + n * math.pi) < .95 * most]
        q[3] = min(turns, key=lambda a: abs(a - self.arm.q[3]))
        return q

    def moves(self, seed, place, height, angle, grip):
        s = self.layout
        above = self.axes(seed, place, s["travel"], angle)
        near, there = above.copy(), above.copy()
        near[2], there[2] = above[2] + s["travel"] - height - s["lift"], (
            above[2] + s["travel"] - height)
        return [{"kind": "ptp", "joints": near, "speed": s["ptp"], "blend": .4 * s["lift"]},
                {"kind": "lin", "joints": there, "speed": s["lin"], "blend": 0.},
                {"kind": grip},
                {"kind": "lin", "joints": above, "speed": 2 * s["lin"], "blend": 0.}]

    def wait(self, part):
        """Out of the pictures of both cameras."""
        goal = self.seeds[2].copy()
        goal[3] = self.arm.q[3]
        self.arm.go([{"kind": "ptp", "joints": goal, "speed": self.layout["ptp"], "blend": 0.}],
                    part)

    def run(self):
        """A generator: yields (camera, time, number, height of the surface to look at) for each
        photo and wants (x, y, angle) in the document, or None, sent back."""
        s, arm = self.layout, self.arm
        high, top = s["part"][2], s["belt_z"] + s["part"][2]
        floor = s["belt_z"] + s["carrier"][2]
        taught = np.array([*s["pick"], 0.]), np.array([*s["place"], 0.])
        here, there = self.feed(0, 0.), self.change(0, 0.)
        under = last = None  # what camera 2 saw last; when the part before was put down
        since = 0.
        for k in range(self.count):
            m, level = divmod(k, s["stack"])
            seen, known = yield from self.shoot(0, here, k, top)
            if known > arm.time and k:
                self.wait(k)
            arm.hold(known)
            begin = arm.time
            spans = arm.go(self.moves(self.seeds[0], seen, top, seen[2], "close"), k)
            closed = spans[2][1]
            real = self.on_belt(k, closed)
            real[:2, 3] += self.hidden[k][:2]
            grip = np.linalg.inv(self.tip(closed)) @ real
            self.grips.append((closed, math.inf, grip, m, None))
            self.note(closed, "grip", k)
            here = self.feed(k + 1, closed + .15)
            # Camera 2: what was put down before, then, if need be, the next carrier.
            if k:
                own, photo = yield from self.shoot(1, since, k - 1, floor + high * (
                    (k - 1) % s["stack"] + 1))
                self._check(k - 1, own, under)
                under = own
                if level == 0:
                    there = self.change(m, photo)
                else:
                    ready = photo
            if level == 0:
                if self.free(1, there + SETTLE) is None or there + SETTLE + LOOK > arm.time:
                    self.wait(k)
                under, ready = yield from self.shoot(1, there, m, floor)
            arm.hold(ready)
            height = floor + high * (level + 1)
            way = arm.go(self.moves(self.seeds[1], under, height, under[2], "open"), k)
            opened = way[2][1]
            lying = self.tip(opened) @ grip
            lying[:2, 3] += self.hidden[k][2:]
            lying[2, 3] = floor + high * level  # it lies flat
            self.grips[k] = closed, opened, grip, m, np.linalg.inv(self.carrier(m, opened)) @ lying
            self.note(opened, "release", k)
            since = opened
            # Seen from where the lower part, or the carrier, really is.
            base = self.part(k - 1, opened) if level else self.carrier(m, opened)
            self.rows.append({
                "part": k, "carrier": m, "level": level, "photo": known - LOOK,
                "seen": seen, "grip": beside(seen, taught[0]), "under": under,
                "place": beside(under, taught[1]), "off": None,
                "real": beside(spot(lying), spot(base)), "begin": begin, "end": arm.time,
                "cycle": arm.time - last if last is not None else None})
            last = arm.time
        self.wait(self.count - 1)
        own, photo = yield from self.shoot(1, since, self.count - 1, floor + high * (
            (self.count - 1) % s["stack"] + 1))
        self._check(self.count - 1, own, under)
        self.end = max(self.change(self.carriers, photo) + .3, arm.time)

    def _check(self, k, seen, under):
        """How far part k is from what it was put on, as camera 2 sees it."""
        self.rows[k]["off"] = beside(seen, under)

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
                "belts": [b.rate(times) for b in self.belts]}
