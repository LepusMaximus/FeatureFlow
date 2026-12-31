# SPDX-License-Identifier: LGPL-2.1-or-later
"""Robot arms: where the tool is, how the axes get it there, and how a program moves them.

A chain is described by the lines of its axes with all axes at zero, seen from the robot's
foot. That holds for every arm whose axes follow one another, with turning and sliding axes.
Units: mm, rad and s; sliding axes count in mm. Poses are 4 x 4 matrices.
"""
import math

import numpy as np

RAMP = .25  # s, from standstill to full speed of an axis
PUSH = 2500.  # mm/s², how fast the tool gains speed on a line
TURN = math.pi  # rad/s, how fast the tool may turn on a line
STEP = .02  # s between two moments of a plan
GRIP = .4  # s for the gripper to open or close


# --- poses ----------------------------------------------------------------------------------

def _hat(v):
    return np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])


def turned(axis, angle):
    """Rotation matrix about a unit vector."""
    k = _hat(axis)
    return np.eye(3) + math.sin(angle) * k + (1 - math.cos(angle)) * k @ k


def twist(turn):
    """Rotation vector of a rotation matrix; its length is the angle from 0 to pi."""
    v = .5 * np.array([turn[2, 1] - turn[1, 2], turn[0, 2] - turn[2, 0], turn[1, 0] - turn[0, 1]])
    sin, cos = np.linalg.norm(v), (np.trace(turn) - 1) / 2
    angle = math.atan2(sin, cos)
    if sin > 1e-6:
        return v * angle / sin
    if cos > 0:
        return v
    # Half a turn: the axis is in the symmetric part.
    sym = (turn + np.eye(3)) / 2
    axis = sym[:, int(np.argmax(np.diag(sym)))]
    return math.pi * axis / np.linalg.norm(axis)


def pose(turn=None, place=(0, 0, 0)):
    out = np.eye(4)
    if turn is not None:
        out[:3, :3] = turn
    out[:3, 3] = place
    return out


def between(one, two, share):
    """The pose on the straight way, turning evenly about one axis."""
    way = twist(two[:3, :3] @ one[:3, :3].T)
    angle = np.linalg.norm(way)
    turn = turned(way / angle, angle * share) if angle > 1e-9 else np.eye(3)
    return pose(turn @ one[:3, :3], one[:3, 3] + share * (two[:3, 3] - one[:3, 3]))


# --- the arm --------------------------------------------------------------------------------

class Chain:
    """axes: dicts with turn (bool), point, way, low, high and speed; tool: pose at zero."""

    def __init__(self, axes, tool):
        self.turn = np.array([bool(a["turn"]) for a in axes])
        self.point = np.array([a["point"] for a in axes], float).reshape(-1, 3)
        way = np.array([a["way"] for a in axes], float).reshape(-1, 3)
        self.way = way / np.linalg.norm(way, axis=1)[:, None]
        self.low = np.array([a["low"] for a in axes], float)
        self.high = np.array([a["high"] for a in axes], float)
        self.speed = np.array([a["speed"] for a in axes], float)
        self.tool = np.array(tool, float)
        self.count = len(axes)
        # One mm of a sliding axis moves as much as this angle does at arm's length.
        self.reach = max(100., float(np.ptp(np.vstack([self.point, self.tool[:3, 3]]), axis=0).max()))
        self.size = np.where(self.turn, 1., self.reach)

    def links(self, q):
        """How far each link has moved from its place at zero: count + 1 poses, foot first."""
        out = [np.eye(4)]
        for i in range(self.count):
            if self.turn[i]:
                turn = turned(self.way[i], q[i])
                move = pose(turn, self.point[i] - turn @ self.point[i])
            else:
                move = pose(None, self.way[i] * q[i])
            out.append(out[-1] @ move)
        return out

    def tip(self, q):
        return self.links(q)[-1] @ self.tool

    def jacobian(self, q):
        """(tool pose, 6 x count matrix) for the tool's speed and turning speed."""
        links = self.links(q)
        tip = links[-1] @ self.tool
        out = np.zeros((6, self.count))
        for i in range(self.count):
            way = links[i][:3, :3] @ self.way[i]
            if self.turn[i]:
                at = links[i][:3, :3] @ self.point[i] + links[i][:3, 3]
                out[:3, i], out[3:, i] = np.cross(way, tip[:3, 3] - at), way
            else:
                out[:3, i] = way
        return tip, out

    def inside(self, q, slack=1e-6):
        return (q >= self.low - slack) & (q <= self.high + slack)

    def solve(self, goal, start, rounds=80):
        """(axes that bring the tool to the pose, angle still missing), or (None, 0).

        Starts at the given axes and stays near them. An arm with fewer than six axes reaches
        the place and turns the tool as closely as it can.
        """
        q = np.clip(np.array(start, float), self.low, self.high)
        full, last, best = self.count >= 6, None, None
        for _round in range(rounds):
            tip, j = self.jacobian(q)
            far = goal[:3, 3] - tip[:3, 3]
            off = twist(goal[:3, :3] @ tip[:3, :3].T)
            miss, angle = np.linalg.norm(far), np.linalg.norm(off)
            if miss < 1e-3 and (angle < 1e-5 or not full):
                if angle < 1e-5:
                    return q, 0.
                if best is None or angle < best[1] - 1e-7:
                    best = (q.copy(), angle)
                elif last is not None and angle > last - 1e-7:
                    return best
            last = angle
            place, spin = j[:3] * self.size / self.reach, j[3:] * self.size
            far = far / self.reach
            # Axes at an end stop that would have to go beyond it are left out.
            free = np.ones(self.count, bool)
            for _try in range(self.count):
                step = np.zeros(self.count)
                step[free] = self._step(place[:, free], spin[:, free], far, off, full)
                most = np.abs(step).max()
                step *= min(1., .4 / most) if most > 0 else 1.
                step *= self.size
                stuck = free & ((q + step > self.high) & (q >= self.high)
                                | (q + step < self.low) & (q <= self.low))
                if not stuck.any() or stuck.sum() == free.sum():
                    break
                free &= ~stuck
            q = np.clip(q + step, self.low, self.high)
        return best or (None, 0.)

    @staticmethod
    def _step(place, spin, far, off, full):
        if full:
            j, e = np.vstack([place, spin]), np.concatenate([far, off])
            damp = 1e-9 + 1e-3 * float(e @ e)
            return np.linalg.solve(j.T @ j + damp * np.eye(j.shape[1]), j.T @ e)
        # First the place; what freedom is left turns the tool.
        back = np.linalg.pinv(place, 1e-4)
        step = back @ far
        rest = np.eye(place.shape[1]) - back @ place
        return step + rest @ (np.linalg.pinv(spin @ rest, 1e-3) @ (off - spin @ step))

    def find(self, goal, start, tries=24):
        """Like solve, but looks for other arm positions when there is no way from the start."""
        q, angle = self.solve(goal, start)
        if q is not None and angle < 1e-3:
            return q, angle
        random, found = np.random.default_rng(1), (q, angle)
        for _try in range(tries):
            q, angle = self.solve(goal, random.uniform(self.low, self.high))
            if q is not None and (found[0] is None or angle < found[1]):
                found = (q, angle)
                if angle < 1e-3:
                    break
        return found


# --- moves ----------------------------------------------------------------------------------

class Ramp:
    """A way of the given length: speeding up, even speed, slowing down."""

    def __init__(self, length, speed, push):
        self.length = length
        self.up = speed / push
        if length < speed * self.up:
            self.up = math.sqrt(length / push)
            speed = length / self.up if self.up else 0.
        self.time = length / speed + self.up if speed else 0.
        self.push = push

    def at(self, t):
        t = np.clip(t, 0, self.time)
        left = self.time - t
        top = self.push * self.up
        return np.where(t < self.up, .5 * self.push * t * t, np.where(
            left < self.up, self.length - .5 * self.push * left * left, top * (t - self.up / 2)))


class Move:
    """Axes over the time of one step; without a ramp the robot stands still."""

    def __init__(self, step, shares, axes, ramp=None, time=0.):
        self.step, self.shares, self.axes, self.ramp = step, shares, axes, ramp
        self.time = ramp.time if ramp else time
        self.first, self.last = axes[0], axes[-1]
        self.start = 0.

    def at(self, t):
        t = np.atleast_1d(t)
        if self.ramp is None or not self.ramp.length:
            return np.repeat(self.last[None], len(t), 0)
        share = self.ramp.at(t) / self.ramp.length
        return np.column_stack([np.interp(share, self.shares, c) for c in self.axes.T])


def ptp(chain, step, start, goal, percent):
    """All axes start and stop together, the slowest one as fast as it may."""
    way = np.abs(goal - start)
    speed = chain.speed * max(percent, .1) / 100
    slow = float((way / speed).max())
    if slow < 1e-9:
        return Move(step, np.array([0., 1.]), np.array([start, goal]))
    ramp = Ramp(1., 1 / slow, 1 / slow / RAMP * max(percent, .1) / 100)
    return Move(step, np.array([0., 1.]), np.array([start, goal]), ramp)


def arc(one, over, two):
    """(center, axis, angle, radius) of the arc through three places; None if they are in line."""
    a, b = over - one, two - one
    n = np.cross(a, b)
    if np.linalg.norm(n) < 1e-6 * max(a @ a, b @ b, 1e-9):
        return None
    center = one + (np.cross(n, a) * (b @ b) + np.cross(b, n) * (a @ a)) / (2 * n @ n)
    n = n / np.linalg.norm(n)
    r = one - center

    def angle(p):
        found = math.atan2(n @ np.cross(r, p - center), r @ (p - center))
        return found if found > 0 else found + 2 * math.pi

    return center, n, angle(two), float(np.linalg.norm(r))


class Blocked(Exception):
    """A move that cannot be made: (reason, number of the axis or None)."""


def path(chain, step, start, goal, speed, over=None):
    """(Move, slowed-down axis or None) with the tool on a line, or on an arc over a place."""
    one = chain.tip(start)
    bow = arc(one[:3, 3], over, goal[:3, 3]) if over is not None else None
    if over is not None and bow is None:
        raise Blocked("arc", None)
    length = bow[2] * bow[3] if bow else float(np.linalg.norm(goal[:3, 3] - one[:3, 3]))
    angle = float(np.linalg.norm(twist(goal[:3, :3] @ one[:3, :3].T)))
    if length < 1e-6 and angle < 1e-6:
        return Move(step, np.array([0., 1.]), np.array([start, start])), None
    count = int(np.clip(max(length / 8, angle / .06, bow[2] / .04 if bow else 0), 8, 240))
    shares, axes = np.linspace(0, 1, count + 1), [np.array(start, float)]
    for share in shares[1:]:
        want = between(one, goal, share)
        if bow:
            center, n, whole, _r = bow
            want[:3, 3] = center + turned(n, whole * share) @ (one[:3, 3] - center)
        q, _angle = chain.solve(want, axes[-1], 40)
        if q is None:
            stops = np.flatnonzero((axes[-1] <= chain.low + 1e-6) | (axes[-1] >= chain.high - 1e-6))
            raise Blocked("limit" if len(stops) else "reach", int(stops[0]) if len(stops) else None)
        if (np.abs(q - axes[-1]) / chain.size).max() > .6:
            raise Blocked("singular", int(np.argmax(np.abs(q - axes[-1]) / chain.size)))
        axes.append(q)
    axes = np.array(axes)
    # As fast as wanted, unless the tool turns too fast or an axis cannot follow.
    unit = max(length, 1e-9) if length >= 1e-6 else angle * 100
    wanted = min(speed, TURN * unit / angle if angle > 1e-9 else speed)
    need = np.abs(np.diff(axes, axis=0)) * count / unit / chain.speed  # s per mm for each axis
    slowest = float(need.max())
    slow = int(np.argmax(need.max(0))) if slowest * wanted > 1.0001 else None
    allowed = min(wanted, 1 / slowest) if slowest > 0 else wanted
    return Move(step, shares, axes, Ramp(unit, allowed, PUSH)), (
        slow if allowed < .7 * wanted else None)


def _overlap(chain, one, two, radius):
    """Time that two moves share, so that the tool leaves the corner by the radius at most."""
    if radius <= 0 or not one.ramp or not two.ramp:
        return 0.
    low, high = 0., min(one.time, two.time) / 2
    corner = chain.tip(one.last)[:3, 3]

    def far(t):
        return max(np.linalg.norm(chain.tip(q)[:3, 3] - corner)
                   for q in (one.at(one.time - t)[0], two.at(t)[0]))

    if far(high) <= radius:
        return high
    for _i in range(18):
        middle = (low + high) / 2
        low, high = (middle, high) if far(middle) <= radius else (low, middle)
    return low


def plan(chain, steps, start, cache=None):
    """What the program does over time.

    steps: dicts with kind (ptp, lin, circ, wait, open, close), joints, over, speed, blend, time.
    Returns a dict: times, axes (moments x count), step (number per moment), tips (poses),
    grips [(time, closes)], problems [(step, reason, axis)], done (steps that are possible),
    and spans [(begin, end)] of each step.
    """
    cache = {} if cache is None else cache
    moves, radii, problems, q = [], [], [], np.array(start, float)
    for number, step in enumerate(steps):
        kind = step["kind"]
        if kind in ("ptp", "lin", "circ"):
            goal = np.array(step["joints"], float)
            outside = np.flatnonzero(~chain.inside(goal, 1e-4))
            if len(goal) != chain.count or len(outside):
                problems.append((number, "limit", int(outside[0]) if len(outside) else None))
                break
            key = (kind, q.tobytes(), goal.tobytes(), step["speed"], tuple(step.get("over", ())))
            if key not in cache:
                try:
                    if kind == "ptp":
                        cache[key] = ptp(chain, number, q, goal, step["speed"]), None
                    else:
                        over = chain.tip(np.array(step["over"], float))[:3, 3] if (
                            kind == "circ") else None
                        cache[key] = path(chain, number, q, chain.tip(goal), step["speed"], over)
                except Blocked as error:
                    cache[key] = error
            found = cache[key]
            if isinstance(found, Blocked):
                problems.append((number, *found.args))
                break
            made, slow = found
            move = Move(number, made.shares, made.axes, made.ramp)
            if slow is not None:
                problems.append((number, "slow", slow))
            radii.append(step.get("blend", 0.))
        else:
            move = Move(number, None, np.array([q]), None,
                        step.get("time", 1.) if kind in ("wait", "photo") else GRIP)
            radii.append(0.)
        moves.append(move)
        q = move.last
    end = 0.
    for i, move in enumerate(moves):
        shared = _overlap(chain, moves[i - 1], move, radii[i - 1]) if i else 0.
        move.start = end - shared
        end = move.start + move.time
    times = np.linspace(0, end, max(2, int(math.ceil(end / STEP)) + 1))
    axes, number = np.repeat(np.array(start, float)[None], len(times), 0), np.zeros(len(times), int)
    for i, move in enumerate(moves):
        begun = times >= move.start
        # In the shared time the way of the next move is added to that of the last one.
        axes[begun] += move.at(times[begun] - move.start) - move.first
        number[begun] = move.step
    return {"times": times, "axes": axes, "step": number,
            "tips": np.array([chain.tip(a) for a in axes]), "problems": problems,
            "grips": [(m.start, steps[m.step]["kind"] == "close") for m in moves
                      if steps[m.step]["kind"] in ("open", "close")],
            "spans": [(m.start, m.start + m.time) for m in moves], "done": len(moves)}
