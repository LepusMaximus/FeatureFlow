# SPDX-License-Identifier: LGPL-2.1-or-later
"""Motion of rigid parts that are held together by joints: multibody dynamics.

Each part has a position, a rotation and their speeds. A joint is a set of conditions, and
the forces that keep them (Lagrange multipliers) are the forces in the joint. Conditions
that say the same twice, usual in assemblies, share the force in the way with the smallest
sum of squares. Units are mm, N, t and s, so torques are in N mm.

Every condition is one row for two parts i and j, with a point and an axis on each:
"along"  the distance of the points along an axis fixed on i stays the same
"dot"    the angle between an axis on i and one on j stays the same
"apart"  the distance of the points, seen along the axis on i, stays the same
"drive"  slide * speed along the axis on i + turn * speed of rotation about it = goal
"gear"   first * rotation of i about its axis + second * rotation of j about its axis = 0
"rack"   speed of i along its axis = first * rotation of j about its axis
"""
import os

import numpy as np
from scipy.integrate import solve_ivp

from femcore import Failed, say

KINDS = ("along", "dot", "apart", "drive", "gear", "rack")
GRAVITY = 9810.


def _cross(a, b):
    """np.cross for rows, without its overhead."""
    return np.stack([a[:, 1] * b[:, 2] - a[:, 2] * b[:, 1], a[:, 2] * b[:, 0] - a[:, 0] * b[:, 2],
                     a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]], axis=1)


def _dot(a, b):
    return np.einsum("ij,ij->i", a, b)


def _matrices(q):
    """Rotation matrices of the rows (w, x, y, z)."""
    w, x, y, z = (q / np.linalg.norm(q, axis=1)[:, None]).T
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y),
                     2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
                     2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
                    axis=1).reshape(-1, 3, 3)


def _spin(q, turn):
    """The change of the quaternions for a rotation with these speeds."""
    w, xyz = q[:, :1], q[:, 1:]
    return .5 * np.hstack([-_dot(turn, xyz)[:, None], w * turn + _cross(turn, xyz)])


class Rows:
    """Conditions as arrays. Points and axes are given at the start, in the assembly."""

    def __init__(self, rows, centers):
        def vectors(name):
            return np.array([r.get(name, (0, 0, 0)) for r in rows], float).reshape(-1, 3)

        self.count = len(rows)
        self.i = np.array([r["i"] for r in rows], int)
        self.j = np.array([r["j"] for r in rows], int)
        self.a = vectors("p") - centers[self.i]
        self.b = vectors("q") - centers[self.j]
        self.n, self.m = vectors("n"), vectors("m")
        self.first = np.array([r.get("first", 0) for r in rows], float)
        self.second = np.array([r.get("second", 0) for r in rows], float)
        kind = np.array([KINDS.index(r["kind"]) for r in rows], int)
        self.along, self.dot, self.apart, self.drive, self.gear, self.rack = (
            np.flatnonzero(kind == k) for k in range(len(KINDS)))
        self.start = np.zeros(self.count)
        self.held = np.concatenate([self.along, self.dot, self.apart])

    def look(self, x, turned):
        """The rows for a position: (J for v and rotation of i and of j, what they hold)."""
        i, j = self.i, self.j
        a = np.einsum("ijk,ik->ij", turned[i], self.a)
        b = np.einsum("ijk,ik->ij", turned[j], self.b)
        n = np.einsum("ijk,ik->ij", turned[i], self.n)
        m = np.einsum("ijk,ik->ij", turned[j], self.m)
        d = x[j] + b - x[i] - a
        line, spin_i, spin_j = (np.zeros((self.count, 3)) for _k in range(3))
        held = np.zeros(self.count)
        k = self.along
        line[k], held[k] = n[k], _dot(n[k], d[k])
        k = self.apart
        across = d[k] - n[k] * _dot(n[k], d[k])[:, None]
        held[k] = np.linalg.norm(across, axis=1)
        line[k] = across / np.maximum(held[k], 1e-12)[:, None]
        k = self.drive
        line[k] = n[k] * self.first[k, None]
        # The speed of the point on j as seen from i, along the line.
        spin_i = -_cross(a, line) - _cross(d, line)
        spin_j = _cross(b, line)
        line_i, line_j = -line, line
        spin_i[k] -= n[k] * self.second[k, None]
        spin_j[k] += n[k] * self.second[k, None]
        k = self.dot
        spin_i[k] = _cross(n[k], m[k])
        spin_j[k] = -spin_i[k]
        held[k] = _dot(n[k], m[k])
        k = self.gear
        spin_i[k] = n[k] * self.first[k, None]
        spin_j[k] = m[k] * self.second[k, None]
        k = self.rack
        line_i, line_j = line_i.copy(), line_j.copy()
        line_i[k], line_j[k] = n[k], 0
        spin_j[k] = -m[k] * self.first[k, None]
        self._now = a, b, n, m, d, line, held
        return np.stack([np.hstack([line_i, spin_i]), np.hstack([line_j, spin_j])], 1), held

    def rest(self, v, w):
        """The acceleration in each row while no part is accelerated."""
        a, b, n, m, d, line, held = self._now
        wi, wj = w[self.i], w[self.j]
        own = v[self.j] + _cross(wj, b) - v[self.i] - _cross(wi, a)  # speed of d
        seen = own - _cross(wi, d)  # the same as seen from i
        pull = (_cross(wj, _cross(wj, b)) - _cross(wi, _cross(wi, a))
                - _cross(wi, _cross(wi, d)) - 2 * _cross(wi, seen))
        out = _dot(line, pull)
        k = self.apart
        flat = seen[k] - n[k] * _dot(n[k], seen[k])[:, None]
        out[k] += (_dot(flat, flat) - _dot(line[k], flat) ** 2) / np.maximum(held[k], 1e-12)
        k = self.drive
        out[k] += self.second[k] * _dot(_cross(wi[k], n[k]), wj[k])
        k = self.dot
        one, two = _cross(wi[k], n[k]), _cross(wj[k], m[k])
        out[k] = (_dot(_cross(wi[k], one), m[k]) + 2 * _dot(one, two)
                  + _dot(n[k], _cross(wj[k], two)))
        out[self.gear] = 0
        out[self.rack] = 0
        return out


class System:
    def __init__(self, job):
        bodies = job["bodies"]
        self.count = len(bodies)
        self.center = np.array([b["center"] for b in bodies], float)
        self.free = np.array([not b["fixed"] for b in bodies])
        self.mass = np.array([b["mass"] for b in bodies], float)
        self.inertia = np.array([b["inertia"] for b in bodies], float).reshape(-1, 3, 3)
        self.light = np.where(self.free, 1 / self.mass, 0)
        self.easy = np.linalg.inv(self.inertia) * self.free[:, None, None]
        self.gravity = np.array(job.get("gravity", (0, 0, 0)), float)
        self.loads = [(f["body"], np.array(f["point"], float) - self.center[f["body"]],
                       np.array(f["vector"], float)) for f in job.get("forces", ())]
        self.rows = Rows(job["rows"], self.center)
        self.axes = Rows(job["axes"], self.center)  # what can turn or slide in the joints
        self.goal = np.array([r.get("goal", 0) for r in job["rows"]], float)

        def of(name, usual):
            return np.array([a.get(name, usual) for a in job["axes"]], float)

        self.push, self.damper = of("push", 0), of("damper", 0)
        self.spring, self.relaxed = of("spring", 0), of("relaxed", 0)
        self.low, self.high = of("low", -np.inf), of("high", np.inf)
        self.stops = np.isfinite(self.low) | np.isfinite(self.high)
        x, turned = self.center, np.tile(np.eye(3), (self.count, 1, 1))
        self.rows.start = self.rows.look(x, turned)[1].copy()

    # --- small helpers ----------------------------------------------------------------
    def split(self, state):
        n = self.count
        return (state[:3 * n].reshape(n, 3), state[3 * n:7 * n].reshape(n, 4),
                state[7 * n:10 * n].reshape(n, 3), state[10 * n:13 * n].reshape(n, 3),
                state[13 * n:])

    def _full(self, rows, part):
        """The rows for the speeds of all parts."""
        full = np.zeros((rows.count, self.count, 6))
        k = np.arange(rows.count)
        np.add.at(full, (k, rows.i), part[:, 0])
        np.add.at(full, (k, rows.j), part[:, 1])
        return full

    def _reply(self, full, turned):
        """Accelerations of all parts for a unit force in each row."""
        out = np.empty_like(full)
        out[:, :, :3] = full[:, :, :3] * self.light[None, :, None]
        easy = turned @ self.easy @ turned.transpose(0, 2, 1)
        out[:, :, 3:] = np.einsum("bij,rbj->rbi", easy, full[:, :, 3:])
        return out, easy

    @staticmethod
    def _solver(full, reply):
        """A function that finds the forces in the rows for a wanted acceleration."""
        r = len(full)
        matrix = full.reshape(r, -1) @ reply.reshape(r, -1).T
        size = np.sqrt(np.maximum(np.diag(matrix), 1e-300))
        values, vectors = np.linalg.eigh(matrix / size[:, None] / size[None])
        good = values > 1e-9 * max(values[-1], 1) if r else np.zeros(0, bool)
        vectors, values = vectors[:, good], values[good]

        def solve(wanted):
            return vectors @ ((vectors.T @ (wanted / size)) / values) / size

        solve.rank = int(good.sum())
        return solve

    # --- movement ---------------------------------------------------------------------
    def forces(self, turned, w, axis, places, part, full):
        """Forces and torques on the parts from outside, and those along the joint axes."""
        out = np.zeros((self.count, 6))
        out[:, :3] = self.gravity * self.mass[:, None]
        world = turned @ self.inertia @ turned.transpose(0, 2, 1)
        out[:, 3:] = -_cross(w, np.einsum("bij,bj->bi", world, w))
        for body, at, force in self.loads:
            out[body, :3] += force
            out[body, 3:] += np.cross(turned[body] @ at, force)
        if not self.axes.count:
            return out, np.zeros(0)
        push = self.push - self.spring * (places - self.relaxed) - self.damper * axis
        if self.stops.any():
            # An end stop is a stiff spring with a damper, made for the mass that it meets.
            matrix = np.einsum("rbk,rbk->r", full, self._reply(full, turned)[0])
            stiff = (2 * np.pi * 60) ** 2 / np.maximum(matrix, 1e-300)
            over = np.maximum(places - self.high, 0) + np.minimum(places - self.low, 0)
            hit = np.where(over != 0, -stiff * over
                           - 1.2 * np.sqrt(stiff / np.maximum(matrix, 1e-300)) * axis, 0)
            push = push + np.where(hit * over < 0, hit, 0)  # a stop never pulls
        out += np.einsum("r,rbk->bk", push, full)
        return out, push

    def look(self, _t, state, more=False):
        """The change of the state; with more, also the forces in the rows and along axes."""
        x, q, v, w, places = self.split(state)
        turned = _matrices(q)
        speeds = np.hstack([v, w])
        part, _held = self.rows.look(x, turned)
        full = self._full(self.rows, part)
        reply, easy = self._reply(full, turned)
        own, _held = self.axes.look(x, turned)
        across = self._full(self.axes, own)
        axis = np.einsum("rbk,bk->r", across, speeds)
        outside, push = self.forces(turned, w, axis, places, own, across)
        quick = np.hstack([outside[:, :3] * self.light[:, None],
                           np.einsum("bij,bj->bi", easy, outside[:, 3:])])
        solve = self._solver(full, reply)
        wanted = -self.rows.rest(v, w) - np.einsum("rbk,bk->r", full, quick)
        held = solve(wanted)
        quick = quick + np.einsum("r,rbk->bk", held, reply)
        change = np.concatenate([v.ravel(), _spin(q, w).ravel(), quick[:, :3].ravel(),
                                 quick[:, 3:].ravel(), axis])
        return (change, held, push, part, axis) if more else change

    def settle(self, state):
        """Puts the parts exactly back onto the joints. Returns (state, what is left over)."""
        x, q, v, w, places = (a.copy() for a in self.split(state))
        k = self.rows.held
        size = max(float(np.ptp(self.center, axis=0).max()), 1.)
        for _i in range(8):
            q /= np.linalg.norm(q, axis=1)[:, None]
            turned = _matrices(q)
            part, held = self.rows.look(x, turned)
            full = self._full(self.rows, part)
            reply, _easy = self._reply(full, turned)
            solve = self._solver(full, reply)
            off = np.zeros(self.rows.count)
            off[k] = self.rows.start[k] - held[k]
            if np.abs(off).max(initial=0) < 1e-10 * size:
                break
            step = np.einsum("r,rbk->bk", solve(off), reply)
            x += step[:, :3]
            q += _spin(q, step[:, 3:])
        speeds = np.hstack([v, w])
        lacking = self.goal - np.einsum("rbk,bk->r", full, speeds)
        speeds = speeds + np.einsum("r,rbk->bk", solve(lacking), reply)
        left = self.goal - np.einsum("rbk,bk->r", full, speeds)
        self.rank = solve.rank
        most = max(np.abs(left).max(initial=0) / max(np.abs(self.goal).max(initial=0), 1.),
                   np.abs(off).max(initial=0) / size)
        return np.concatenate([x.ravel(), q.ravel(), speeds[:, :3].ravel(),
                               speeds[:, 3:].ravel(), places]), most


def simulate(job, progress=lambda i, n: None):
    """Dictionary of arrays over time."""
    system = System(job)
    n = system.count
    steps, end = job["steps"], job["duration"]
    times = np.linspace(0, end, steps + 1)
    state = np.concatenate([system.center.ravel(), np.tile([1., 0, 0, 0], n), np.zeros(6 * n),
                            np.array([a.get("place", 0) for a in job["axes"]], float)])
    state, left = system.settle(state)
    if left > 1e-5:
        raise Failed("blocked", 0)
    if system.rank >= 6 * system.free.sum() and not system.goal.any():
        raise Failed("rigid")
    size = max(float(np.ptp(system.center, axis=0).max()), 10.)
    small = np.concatenate([np.full(3 * n, 1e-7 * size), np.full(4 * n, 1e-8),
                            np.full(3 * n, 1e-5 * size), np.full(3 * n, 1e-6),
                            np.full(len(job["axes"]), 1e-7)])
    keep = {name: [] for name in ("places", "turns", "speeds", "spins", "axes", "axis_speeds",
                                  "held", "pushes", "force", "torque")}
    # A motor's own force is told by itself, not as a force in the joint.
    joints = np.array([r["joint"] for r in job["rows"]], int)
    plain = np.array([k for k, r in enumerate(job["rows"]) if not r.get("motor")], int)

    def note(t):
        x, q, v, w, axes = system.split(state)
        _change, held, push, part, axis = system.look(t, state, True)
        force, torque = np.zeros((job["joints"], 3)), np.zeros((job["joints"], 3))
        b = system.rows._now[1]
        line, spin = held[:, None] * part[:, 1, :3], held[:, None] * part[:, 1, 3:]
        np.add.at(force, joints[plain], line[plain])
        np.add.at(torque, joints[plain], (spin - _cross(b, line))[plain])
        for name, value in zip(keep, (x, _matrices(q), v, w, axes, axis, held, push,
                                      np.linalg.norm(force, axis=1),
                                      np.linalg.norm(torque, axis=1))):
            keep[name].append(np.array(value))

    note(0)
    for i in range(steps):
        found = solve_ivp(system.look, times[i:i + 2], state, method="DOP853", rtol=1e-7,
                          atol=small, max_step=end / steps)
        if not found.success or not np.isfinite(found.y[:, -1]).all():
            raise Failed("blocked", f"{times[i]:.3g}")
        state, left = system.settle(found.y[:, -1])
        if left > 1e-4:
            raise Failed("blocked", f"{times[i]:.3g}")
        note(times[i + 1])
        progress(i + 1, steps)
    return dict({name: np.array(value) for name, value in keep.items()}, times=times,
                center=system.center, freedom=6 * int(system.free.sum()) - system.rank)


def _fastest(found, points, solid):
    """The highest speed of any point at each time."""
    out = np.zeros(len(found["times"]))
    for body in np.unique(solid):
        at = points[solid == body] - found["center"][body]
        for k in range(len(out)):
            turned = at @ found["turns"][k, body].T
            speed = found["speeds"][k, body] + _cross(
                np.broadcast_to(found["spins"][k, body], turned.shape), turned)
            out[k] = max(out[k], np.sqrt(_dot(speed, speed).max()))
    return out


def motion(job, folder):
    say("PHASE solve")
    found = simulate(job, lambda i, n: say("STEP", i, n))
    with np.load(os.path.join(folder, "bodies.npz")) as shape:
        shape = dict(shape)
    np.savez(os.path.join(folder, "part_result.npz"), cells=0,
             history_speed=_fastest(found, shape["points"], shape["solid"]),
             names=np.array(job["names"]), signs=np.array(job["signs"]),
             goals=np.array([r.get("goal", 0) for r in job["rows"]], float),
             motors=np.array([[m["row"], m["joint"], m["turn"]] for m in job["motors"]],
                             int).reshape(-1, 3),
             axis_joints=np.array([[a["joint"], a["second"] != 0] for a in job["axes"]],
                                  int).reshape(-1, 2), **found, **shape)
